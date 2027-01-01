"""Database-backed HTTP behavior, including a real schema migration."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gateway.app import app, get_store
from gateway.billing import billing_summary, create_price_version
from gateway.budget import set_budget_policy
from gateway.store import (AdminCredential, AdminSession, AttemptFact, AuditEvent, LedgerEntry, ModelRoute,
                           RequestFact, Store, UsageEvent, utcnow)
from tests.test_d2_gateway import FakeUpstream
from http.server import ThreadingHTTPServer


class DatabaseGatewayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.database_url = f"sqlite:///{Path(cls.tmp.name) / 'gateway.db'}"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.previous = {name: os.environ.get(name) for name in (
            "GATEWAY_DATABASE_URL", "GATEWAY_KEY_PEPPER", "GATEWAY_UPSTREAM_URL",
            "GATEWAY_UPSTREAM_MODEL", "DEEPSEEK_API_KEY", "GATEWAY_UPSTREAM_EXTRA_BODY",
            "SECOND_PROVIDER_KEY",
            "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
            "GATEWAY_BILLING_CURRENCY", "GATEWAY_ADMIN_COOKIE_SECURE",
            "GATEWAY_PRICE_SCHEDULE_MODE", "GATEWAY_BUDGET_MODE")}
        os.environ.update({"GATEWAY_DATABASE_URL": cls.database_url, "GATEWAY_KEY_PEPPER": "p" * 32,
                           "GATEWAY_UPSTREAM_URL": f"http://127.0.0.1:{cls.server.server_port}/chat/completions",
                           "GATEWAY_UPSTREAM_MODEL": "mock-model", "DEEPSEEK_API_KEY": "test-only-key",
                           "SECOND_PROVIDER_KEY": "second-test-key",
                           "GATEWAY_UPSTREAM_EXTRA_BODY": "{}",
                           "GATEWAY_BILLING_PRICE_VERSION": "test_account_v1",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "test_provider_v1",
                           "GATEWAY_BILLING_CURRENCY": "CNY",
                           "GATEWAY_ADMIN_COOKIE_SECURE": "0",
                           "GATEWAY_PRICE_SCHEDULE_MODE": "0", "GATEWAY_BUDGET_MODE": "0"})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        cls.store = Store(cls.database_url, "p" * 32)
        rates = {"input_uncached": "2.000000000000", "output": "8.000000000000"}
        create_price_version(cls.store, "test_account_v1", "CNY", rates)
        create_price_version(cls.store, "test_provider_v1", "CNY", rates)
        cls.store.create_alias("coding-main")
        cls.store.create_alias("coding-other")
        main_channel = cls.store.create_channel(
            "mock-a", f"http://127.0.0.1:{cls.server.server_port}/a/chat/completions",
            "DEEPSEEK_API_KEY")
        other_channel = cls.store.create_channel(
            "mock-b", f"http://127.0.0.1:{cls.server.server_port}/b/chat/completions",
            "SECOND_PROVIDER_KEY", {"provider_hint": "b"})
        cls.main_route = cls.store.create_route("coding-main", main_channel, "mock-model")
        cls.other_route = cls.store.create_route("coding-other", other_channel, "mock-other")
        cls.tenant = cls.store.create_tenant("A")
        cls.account = cls.store.create_account(cls.tenant, "dev")
        cls.key = cls.store.create_key(cls.account, "laptop", ["coding-main"])
        cls.other_key = cls.store.create_key(cls.account, "other", ["coding-other"])

    @classmethod
    def tearDownClass(cls):
        get_store.cache_clear()
        cls.store.engine.dispose()
        cls.server.shutdown()
        cls.server.server_close()
        for name, value in cls.previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        cls.tmp.cleanup()

    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway")
        FakeUpstream.bodies.clear()
        FakeUpstream.calls.clear()
        FakeUpstream.omit_usage = False

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_admin_console_serves_protected_alert_client(self):
        page = await self.client.get("/admin/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('href="assets/admin.css"', page.text)
        self.assertIn('src="assets/admin.js"', page.text)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertIn("default-src 'none'", page.headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["x-frame-options"], "DENY")
        stylesheet = await self.client.get("/admin/assets/admin.css")
        script = await self.client.get("/admin/assets/admin.js")
        self.assertEqual(stylesheet.status_code, 200)
        self.assertEqual(script.status_code, 200)
        self.assertIn("text/css", stylesheet.headers["content-type"])
        self.assertIn("text/javascript", script.headers["content-type"])
        self.assertIn("/admin/v1/budget-alerts", script.text)
        self.assertEqual((await self.client.get("/admin/v1/budget-alerts")).status_code, 401)

    async def test_budget_alert_feed_scopes_and_redacts_tenant_amounts(self):
        tenant = self.store.create_tenant("alert-feed")
        admin_account = self.store.create_account(tenant, "admin")
        user_account = self.store.create_account(tenant, "user")
        key = self.store.create_key(user_account, "notice", ["coding-main"])
        other_tenant = self.store.create_tenant("other-alert-feed")
        other_account = self.store.create_account(other_tenant, "other")
        other_key = self.store.create_key(other_account, "other", ["coding-main"])
        set_budget_policy(self.store, "tenant", tenant, "limited", "CNY", "10",
                          "daily", "Asia/Shanghai")
        set_budget_policy(self.store, "account", user_account, "limited", "CNY", "10",
                          "daily", "Asia/Shanghai")
        set_budget_policy(self.store, "key", key["id"], "limited", "CNY", "0",
                          "daily", "Asia/Shanghai")
        body = {"model": "coding-main", "messages": [{"role": "user", "content": "hello"}],
                "max_tokens": 10}

        async def denied(plaintext_key):
            response = await self.client.post("/v1/chat/completions", json=body,
                headers={"Authorization": f"Bearer {plaintext_key}"})
            self.assertEqual(response.status_code, 429)

        os.environ["GATEWAY_BUDGET_MODE"] = "1"
        try:
            await denied(key["key"])
            await denied(key["key"])
            set_budget_policy(self.store, "key", key["id"], "inherit")
            set_budget_policy(self.store, "account", user_account, "limited", "CNY", "0",
                              "daily", "Asia/Shanghai")
            await denied(key["key"])
            set_budget_policy(self.store, "account", user_account, "inherit")
            set_budget_policy(self.store, "tenant", tenant, "limited", "CNY", "0",
                              "daily", "Asia/Shanghai")
            await denied(key["key"])
            set_budget_policy(self.store, "tenant", other_tenant, "limited", "CNY", "0",
                              "daily", "Asia/Shanghai")
            await denied(other_key["key"])
        finally:
            os.environ["GATEWAY_BUDGET_MODE"] = "0"
        self.assertEqual(FakeUpstream.calls, [])

        actors = {}
        for label, role, account in (("platform", "platform_admin", admin_account),
                                     ("admin", "tenant_admin", admin_account),
                                     ("user", "user", user_account),
                                     ("foreign", "user", other_account)):
            if label == "platform":
                platform_account = self.store.create_account(tenant, "platform")
                account = platform_account
            password = secrets.token_urlsafe(24)
            username = f"{label}-{account}"
            self.store.create_admin_user(account, username, password, role=role)
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                       base_url="http://gateway")
            login = await client.post("/admin/v1/session", json={
                "username": username, "password": password})
            self.assertEqual(login.status_code, 200)
            actors[label] = client
        try:
            user = actors["user"]
            page = await user.get("/admin/v1/budget-alerts?limit=1")
            self.assertEqual(page.status_code, 200)
            seen = []
            while True:
                payload = page.json()
                seen.extend(payload["data"])
                if payload["next_cursor"] is None:
                    break
                page = await user.get("/admin/v1/budget-alerts?limit=1&cursor="
                                      + payload["next_cursor"])
                self.assertEqual(page.status_code, 200)
            self.assertEqual({row["scope_type"] for row in seen},
                             {"tenant", "account", "key"})
            self.assertEqual(len({row["id"] for row in seen}), 3)
            tenant_notice = next(row for row in seen if row["scope_type"] == "tenant")
            self.assertEqual(tenant_notice["code"], "budget_exceeded")
            self.assertTrue(tenant_notice["created_at"].endswith("+00:00"))
            self.assertNotIn("limit", tenant_notice)
            self.assertNotIn("spent", tenant_notice)
            self.assertIn("limit", next(row for row in seen if row["scope_type"] == "key"))
            admin_rows = (await actors["admin"].get("/admin/v1/budget-alerts")).json()["data"]
            self.assertEqual({row["id"] for row in admin_rows}, {row["id"] for row in seen})
            self.assertIn("limit", next(row for row in admin_rows
                                        if row["scope_type"] == "tenant"))
            foreign_rows = (await actors["foreign"].get(
                "/admin/v1/budget-alerts")).json()["data"]
            self.assertEqual([row["scope_id"] for row in foreign_rows], [other_tenant])
            self.assertEqual((await actors["foreign"].get(
                f"/admin/v1/budget-alerts?cursor={seen[0]['id']}")).status_code, 400)
            platform_rows = (await actors["platform"].get(
                "/admin/v1/budget-alerts?limit=100")).json()["data"]
            self.assertTrue({row["id"] for row in seen}.issubset(
                {row["id"] for row in platform_rows}))
            self.assertEqual((await user.get("/admin/v1/budget-alerts?limit=101")).status_code, 400)
            self.assertEqual((await self.client.get("/admin/v1/budget-alerts")).status_code, 401)
        finally:
            for client in actors.values():
                await client.aclose()

    async def test_budget_management_roles_revision_and_admission(self):
        tenant = self.store.create_tenant("managed-budget")
        platform_account = self.store.create_account(tenant, "platform")
        admin_account = self.store.create_account(tenant, "tenant-admin")
        user_account = self.store.create_account(tenant, "user")
        own_key = self.store.create_key(user_account, "managed", ["coding-main"])
        foreign_tenant = self.store.create_tenant("foreign-budget")
        foreign_account = self.store.create_account(foreign_tenant, "foreign")
        foreign_key = self.store.create_key(foreign_account, "foreign", ["coding-main"])
        actors = {}
        for role, account in (("platform_admin", platform_account),
                              ("tenant_admin", admin_account), ("user", user_account)):
            password = secrets.token_urlsafe(24)
            username = f"{role}-{account}"
            self.store.create_admin_user(account, username, password, role=role)
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                       base_url="http://gateway")
            login = await client.post("/admin/v1/session", json={
                "username": username, "password": password})
            self.assertEqual(login.status_code, 200)
            self.assertEqual(login.json()["role"], role)
            actors[role] = (client, login.json()["csrf_token"])
        try:
            platform, platform_csrf = actors["platform_admin"]
            admin, admin_csrf = actors["tenant_admin"]
            user, user_csrf = actors["user"]
            tenants = await platform.get("/admin/v1/tenants?limit=1")
            self.assertEqual(tenants.status_code, 200)
            self.assertIsNotNone(tenants.json()["next_cursor"])
            self.assertEqual((await admin.get("/admin/v1/tenants")).status_code, 403)
            self.assertEqual((await user.get("/admin/v1/tenants")).status_code, 403)
            self.assertEqual((await platform.get("/admin/v1/tenants?limit=101")).status_code, 400)
            tenant_budget = {"mode": "limited", "currency": "CNY", "limit": "10",
                             "period": "daily", "timezone": "Asia/Shanghai"}
            tenant_url = f"/admin/v1/tenants/{tenant}"
            self.assertEqual((await platform.patch(tenant_url, json={
                "revision": 1, "budget": tenant_budget})).status_code, 403)
            self.assertEqual((await admin.patch(tenant_url, json={
                "revision": 1, "budget": tenant_budget}, headers={
                "X-CSRF-Token": admin_csrf})).status_code, 403)
            set_tenant = await platform.patch(tenant_url, json={
                "revision": 1, "budget": tenant_budget}, headers={
                "X-CSRF-Token": platform_csrf})
            self.assertEqual(set_tenant.status_code, 200)
            self.assertEqual(set_tenant.json()["revision"], 2)
            self.assertEqual(set_tenant.json()["budget"], tenant_budget)
            self.assertEqual((await platform.patch(tenant_url, json={
                "revision": 1, "budget": tenant_budget}, headers={
                "X-CSRF-Token": platform_csrf})).status_code, 409)
            self.assertEqual((await platform.patch(tenant_url, json={
                "revision": 2, "budget": {"mode": "inherit"}}, headers={
                "X-CSRF-Token": platform_csrf})).status_code, 400)
            accounts = await admin.get("/admin/v1/accounts")
            self.assertEqual(accounts.status_code, 200)
            self.assertNotIn(foreign_account, {row["id"] for row in accounts.json()["data"]})
            self.assertEqual([row["id"] for row in (await user.get(
                "/admin/v1/accounts")).json()["data"]], [user_account])
            self.assertEqual((await admin.patch(f"/admin/v1/accounts/{foreign_account}",
                json={"revision": 1, "budget": {"mode": "inherit"}}, headers={
                "X-CSRF-Token": admin_csrf})).status_code, 404)
            account_budget = await admin.patch(f"/admin/v1/accounts/{user_account}",
                json={"revision": 1, "budget": {"mode": "inherit"}}, headers={
                "X-CSRF-Token": admin_csrf})
            self.assertEqual(account_budget.status_code, 200)
            self.assertEqual(account_budget.json()["revision"], 2)
            own_keys = await user.get("/admin/v1/keys")
            self.assertEqual([row["id"] for row in own_keys.json()["data"]], [own_key["id"]])
            admin_keys = await admin.get("/admin/v1/keys")
            self.assertNotIn(foreign_key["id"], {row["id"] for row in admin_keys.json()["data"]})
            self.assertEqual((await admin.get(f"/admin/v1/keys?account_id={foreign_account}"))
                             .json()["data"], [])
            self.assertEqual((await admin.get(f"/admin/v1/keys?cursor={foreign_key['id']}"))
                             .status_code, 400)
            self.assertEqual([row["id"] for row in (await platform.get(
                f"/admin/v1/keys?account_id={foreign_account}"))
                .json()["data"]], [foreign_key["id"]])
            key_url = f"/admin/v1/keys/{own_key['id']}"
            key_budget = {**tenant_budget, "limit": "0"}
            self.assertEqual((await user.patch(key_url, json={
                "revision": 1, "budget": key_budget}, headers={
                "X-CSRF-Token": user_csrf})).status_code, 403)
            self.assertEqual((await admin.patch(f"/admin/v1/keys/{foreign_key['id']}",
                json={"revision": 1, "budget": key_budget}, headers={
                "X-CSRF-Token": admin_csrf})).status_code, 404)
            set_key = await admin.patch(key_url, json={"revision": 1,
                "budget": key_budget}, headers={"X-CSRF-Token": admin_csrf})
            self.assertEqual(set_key.status_code, 200)
            self.assertEqual(set_key.json()["revision"], 2)
            with Session(self.store.engine) as session:
                actor_ids = list(session.scalars(select(AuditEvent.actor_account_id).where(
                    AuditEvent.action == "budget.policy_set",
                    AuditEvent.subject_id.in_((tenant, user_account, own_key["id"])))))
            self.assertCountEqual(actor_ids, [platform_account, admin_account, admin_account])
            os.environ["GATEWAY_BUDGET_MODE"] = "1"
            try:
                blocked = await self.client.post("/v1/chat/completions", json={
                    "model": "coding-main", "messages": [{"role": "user", "content": "hello"}],
                    "max_tokens": 10}, headers={"Authorization": f"Bearer {own_key['key']}"})
                self.assertEqual(blocked.status_code, 429)
                self.assertEqual(blocked.json()["error"]["code"], "budget_exceeded")
                self.assertEqual(FakeUpstream.calls, [])
            finally:
                os.environ["GATEWAY_BUDGET_MODE"] = "0"
        finally:
            for client, _ in actors.values():
                await client.aclose()

    async def test_budget_blocks_chat_before_upstream(self):
        tenant = self.store.create_tenant("chat-budget")
        account = self.store.create_account(tenant, "dev")
        key = self.store.create_key(account, "budget", ["coding-main"])
        set_budget_policy(self.store, "tenant", tenant, "limited", "CNY", "0",
                          "daily", "Asia/Shanghai")
        os.environ["GATEWAY_BUDGET_MODE"] = "1"
        try:
            response = await self.client.post("/v1/chat/completions", headers={
                "Authorization": f"Bearer {key['key']}"}, json={"model": "coding-main",
                "messages": [{"role": "user", "content": "hello"}], "max_tokens": 10})
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.json()["error"]["code"], "budget_exceeded")
            self.assertEqual(response.headers["X-Gateway-Error-Code"], "budget_exceeded")
            self.assertEqual(FakeUpstream.calls, [])
            missing_cap = await self.client.post("/v1/chat/completions", headers={
                "Authorization": f"Bearer {key['key']}"}, json={"model": "coding-main",
                "messages": [{"role": "user", "content": "hello"}]})
            self.assertEqual(missing_cap.status_code, 400)
            self.assertEqual(FakeUpstream.calls, [])
        finally:
            os.environ["GATEWAY_BUDGET_MODE"] = "0"

    async def test_key_grant_and_fact_before_upstream(self):
        body = {"model": "coding-main", "messages": [{"role": "user", "content": "hello"}]}
        bad = await self.client.post("/v1/chat/completions", json=body,
                                     headers={"Authorization": f"Bearer {self.other_key['key']}"})
        self.assertEqual(bad.status_code, 403)
        self.assertFalse(FakeUpstream.bodies)
        headers = {"Authorization": f"Bearer {self.key['key']}"}
        models = await self.client.get("/v1/models", headers=headers)
        self.assertEqual([m["id"] for m in models.json()["data"]], ["coding-main"])
        ok = await self.client.post("/v1/chat/completions", json=body, headers=headers)
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(len(FakeUpstream.bodies), 1)
        rows = self.store.list_requests(self.tenant, self.account)
        self.assertEqual([r["request_id"] for r in rows], [ok.headers["x-request-id"]])
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(request_id=rows[0]["request_id"]).one()
            request = session.get(RequestFact, rows[0]["request_id"])
            self.assertEqual(request.route_id, self.main_route)
            self.assertEqual(attempt.usage_status, "confirmed")
            self.assertEqual(attempt.usage["total_tokens"], 15)
            self.assertIsNotNone(session.get(UsageEvent, f"usage_{attempt.id}"))
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["by_key"][self.key["id"]], "0.000060000000")
        self.store.finish_attempt(rows[0]["request_id"], attempt.id, "completed", attempt.usage)
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "by_key"][self.key["id"]], "0.000060000000")
        call = ok.json()["choices"][0]["message"]["tool_calls"][0]
        body["messages"].extend([ok.json()["choices"][0]["message"],
                                 {"role": "tool", "tool_call_id": call["id"], "content": "done"}])
        second = await self.client.post("/v1/chat/completions", json=body, headers=headers)
        self.assertEqual(second.json()["choices"][0]["message"]["content"], "nonce-local-test")
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "by_key"][self.key["id"]], "0.000120000000")
        self.assertEqual(len(self.store.list_requests(self.tenant, self.account)), 2)
        shown = subprocess.run([sys.executable, "scripts/show_billing.py", "--tenant-id", self.tenant,
                                "--account-id", self.account, "--currency", "CNY"],
                               check=True, capture_output=True, text=True,
                               cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(json.loads(shown.stdout)["by_key"][self.key["id"]], "0.000120000000")
        self.store.revoke_key(self.key["id"])
        self.assertEqual((await self.client.get("/v1/models", headers=headers)).status_code, 401)

    async def test_two_aliases_select_distinct_channels(self):
        key = self.store.create_key(self.account, "both-models", ["coding-main"])
        headers = {"Authorization": f"Bearer {key['key']}"}
        denied = await self.client.post("/v1/chat/completions", headers=headers, json={
            "model": "coding-other", "messages": [{"role": "user", "content": "hello"}]})
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(FakeUpstream.calls)
        self.assertTrue(self.store.grant_key_alias(key["id"], "coding-other"))
        self.assertFalse(self.store.grant_key_alias(key["id"], "coding-other"))
        models = await self.client.get("/v1/models", headers=headers)
        self.assertEqual([item["id"] for item in models.json()["data"]],
                         ["coding-main", "coding-other"])
        for alias in ("coding-main", "coding-other"):
            response = await self.client.post("/v1/chat/completions", headers=headers, json={
                "model": alias, "messages": [{"role": "user", "content": "hello"}]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["model"], alias)
        self.assertEqual([body["model"] for body in FakeUpstream.bodies],
                         ["mock-model", "mock-other"])
        self.assertEqual([call["path"] for call in FakeUpstream.calls],
                         ["/a/chat/completions", "/b/chat/completions"])
        self.assertEqual([call["authorization"] for call in FakeUpstream.calls],
                         ["Bearer test-only-key", "Bearer second-test-key"])
        self.assertEqual(FakeUpstream.bodies[1]["provider_hint"], "b")
        with Session(self.store.engine) as session:
            requests = list(session.scalars(select(RequestFact).where(RequestFact.key_id == key["id"])))
            self.assertEqual({r.route_id for r in requests}, {self.main_route, self.other_route})

    async def test_other_provider_requires_own_price_schedule(self):
        now = utcnow()
        self.store.publish_price_schedule(
            "coding-other", "mock-other", "incorrect-provider", "test-tier", "CNY",
            now - timedelta(minutes=1), now + timedelta(minutes=1),
            "test_account_v1", "test_provider_v1", "test-source")
        key = self.store.create_key(self.account, "other-priced", ["coding-other"])
        saved = {name: os.environ.get(name) for name in (
            "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
            "GATEWAY_BILLING_CURRENCY", "GATEWAY_PRICE_SCHEDULE_MODE")}
        os.environ.update({"GATEWAY_PRICE_SCHEDULE_MODE": "1",
                           "GATEWAY_BILLING_PRICE_VERSION": "",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "", "GATEWAY_BILLING_CURRENCY": ""})
        try:
            response = await self.client.post("/v1/chat/completions", json={
                "model": "coding-other", "messages": [{"role": "user", "content": "hello"}]},
                headers={"Authorization": f"Bearer {key['key']}"})
            self.assertEqual(response.status_code, 503)
            self.assertFalse(FakeUpstream.calls)
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    async def test_stream_usage_is_persisted(self):
        key = self.store.create_key(self.account, "stream", ["coding-main"])
        response = await self.client.post("/v1/chat/completions",
                                          headers={"Authorization": f"Bearer {key['key']}"},
                                          json={"model": "coding-main", "messages": [
                                              {"role": "user", "content": "hello"}], "stream": True})
        self.assertEqual(response.status_code, 200)
        self.assertIn("data: [DONE]", response.text)
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers["x-request-id"]).one()
            self.assertEqual(attempt.status, "completed")
            self.assertEqual(attempt.usage_status, "confirmed")
            self.assertEqual(attempt.usage["total_tokens"], 15)
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["by_key"][key["id"]], "0.000060000000")

    async def test_published_schedule_is_selected_before_upstream(self):
        now = utcnow()
        schedule_id = self.store.publish_price_schedule(
            "coding-main", "mock-model", "mock-a", "test_offpeak", "CNY",
            now - timedelta(minutes=1), now + timedelta(minutes=1),
            "test_account_v1", "test_provider_v1", "test-source")
        key = self.store.create_key(self.account, "scheduled", ["coding-main"])
        saved = {name: os.environ.get(name) for name in (
            "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
            "GATEWAY_BILLING_CURRENCY", "GATEWAY_PRICE_SCHEDULE_MODE",
            "GATEWAY_UPSTREAM_MODEL")}
        os.environ.update({"GATEWAY_PRICE_SCHEDULE_MODE": "1",
                           "GATEWAY_BILLING_PRICE_VERSION": "",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "", "GATEWAY_BILLING_CURRENCY": ""})
        try:
            response = await self.client.post("/v1/chat/completions", json={
                "model": "coding-main", "messages": [{"role": "user", "content": "hello"}]},
                headers={"Authorization": f"Bearer {key['key']}"})
            before = len(FakeUpstream.bodies)
            with Session(self.store.engine) as session, session.begin():
                session.get(ModelRoute, self.main_route).upstream_model = "unpriced-model"
            blocked = await self.client.post("/v1/chat/completions", json={
                "model": "coding-main", "messages": [{"role": "user", "content": "hello"}]},
                headers={"Authorization": f"Bearer {key['key']}"})
            self.assertEqual(blocked.status_code, 503)
            self.assertEqual(len(FakeUpstream.bodies), before)
        finally:
            with Session(self.store.engine) as session, session.begin():
                session.get(ModelRoute, self.main_route).upstream_model = "mock-model"
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        self.assertEqual(response.status_code, 200)
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, response.headers["x-request-id"])
            self.assertEqual((request.price_schedule_id, request.pricing_tier),
                             (schedule_id, "test_offpeak"))
            self.assertIsNotNone(session.query(UsageEvent).filter_by(request_id=request.id).one())

    async def test_missing_usage_stays_pending_and_missing_price_blocks_upstream(self):
        key = self.store.create_key(self.account, "pending", ["coding-main"])
        headers = {"Authorization": f"Bearer {key['key']}"}
        body = {"model": "coding-main", "messages": [{"role": "user", "content": "hello"}]}
        FakeUpstream.omit_usage = True
        response = await self.client.post("/v1/chat/completions", headers=headers, json=body)
        self.assertEqual(response.status_code, 200)
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers["x-request-id"]).one()
            self.assertEqual(attempt.usage_status, "pending")
            self.assertEqual(session.scalar(select(func.count()).select_from(LedgerEntry).where(
                LedgerEntry.key_id == key["id"])), 0)
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["pending_attempt_count"], 1)
        before = len(FakeUpstream.bodies)
        os.environ["GATEWAY_BILLING_PRICE_VERSION"] = "missing_price"
        try:
            blocked = await self.client.post("/v1/chat/completions", headers=headers, json=body)
        finally:
            os.environ["GATEWAY_BILLING_PRICE_VERSION"] = "test_account_v1"
        self.assertEqual(blocked.status_code, 503)
        self.assertEqual(len(FakeUpstream.bodies), before)

    async def test_admin_session_billing_and_tenant_scope(self):
        first_tenant = self.store.create_tenant("billing-first")
        first_account = self.store.create_account(first_tenant, "first")
        first_key = self.store.create_key(first_account, "first", ["coding-main"])
        first_password = secrets.token_urlsafe(24)
        self.store.create_admin_user(first_account, "first-user", first_password)
        second_tenant = self.store.create_tenant("billing-second")
        second_account = self.store.create_account(second_tenant, "second")
        second_key = self.store.create_key(second_account, "second", ["coding-main"])
        self.store.create_admin_user(second_account, "second-user", secrets.token_urlsafe(24))
        body = {"model": "coding-main", "messages": [{"role": "user", "content": "hello"}]}
        first_call = await self.client.post("/v1/chat/completions", json=body,
                                            headers={"Authorization": f"Bearer {first_key['key']}"})
        first_call_again = await self.client.post("/v1/chat/completions", json=body,
                                                  headers={"Authorization": f"Bearer {first_key['key']}"})
        second_call = await self.client.post("/v1/chat/completions", json=body,
                                             headers={"Authorization": f"Bearer {second_key['key']}"})
        self.assertEqual(first_call.status_code, 200)
        self.assertEqual(first_call_again.status_code, 200)
        self.assertEqual(second_call.status_code, 200)
        denied_key = await self.client.get("/admin/v1/usage/summary?currency=CNY",
                                           headers={"Authorization": f"Bearer {first_key['key']}"})
        self.assertEqual(denied_key.status_code, 401)
        wrong_login = await self.client.post("/admin/v1/session", json={
            "username": "first-user", "password": secrets.token_urlsafe(24)})
        self.assertEqual(wrong_login.status_code, 401)
        login = await self.client.post("/admin/v1/session", json={
            "username": "first-user", "password": first_password})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["account_id"], first_account)
        self.assertIn("httponly", login.headers["set-cookie"].lower())
        with Session(self.store.engine) as session:
            credential = session.get(AdminCredential, first_account)
            self.assertNotEqual(credential.password_hash, first_password)
            saved_session = session.query(AdminSession).filter_by(account_id=first_account).one()
            self.assertNotIn(saved_session.id, login.headers["set-cookie"])
        csrf = login.json()["csrf_token"]
        self.assertEqual((await self.client.get("/admin/v1/session")).json()["csrf_token"], csrf)
        summary = await self.client.get("/admin/v1/usage/summary?currency=CNY")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["confirmed_amount"], "0.000120000000")
        self.assertEqual([bucket["group_key"] for bucket in summary.json()["buckets"]],
                         [first_key["id"]])
        denied_scope = await self.client.get(
            f"/admin/v1/usage/summary?currency=CNY&account_id={second_account}")
        self.assertEqual(denied_scope.status_code, 403)
        rows = await self.client.get("/admin/v1/requests")
        self.assertEqual([row["request_id"] for row in rows.json()["data"]],
                         [first_call_again.headers["x-request-id"], first_call.headers["x-request-id"]])
        key_rows = await self.client.get(f"/admin/v1/requests?key_id={first_key['id']}")
        self.assertEqual([row["request_id"] for row in key_rows.json()["data"]],
                         [first_call_again.headers["x-request-id"], first_call.headers["x-request-id"]])
        self.assertEqual((await self.client.get(
            f"/admin/v1/requests?key_id={second_key['id']}")).json()["data"], [])
        page = await self.client.get("/admin/v1/requests?limit=1")
        self.assertEqual(page.json()["data"][0]["request_id"],
                         first_call_again.headers["x-request-id"])
        next_page = await self.client.get(f"/admin/v1/requests?limit=1&cursor={page.json()['next_cursor']}")
        self.assertEqual(next_page.json()["data"][0]["request_id"], first_call.headers["x-request-id"])
        self.assertIsNone(next_page.json()["next_cursor"])
        self.assertEqual((await self.client.get(
            f"/admin/v1/requests?cursor={second_call.headers['x-request-id']}")).status_code, 400)
        own = await self.client.get(
            f"/admin/v1/requests/{first_call.headers['x-request-id']}")
        self.assertEqual(own.json()["attempts"][0]["billable_amount"], "0.000060000000")
        other = await self.client.get(
            f"/admin/v1/requests/{second_call.headers['x-request-id']}")
        self.assertEqual(other.status_code, 404)
        key_body = {"name": "issued-by-session", "allowed_models": ["coding-main"]}
        key_headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "test-creation-seed-0001"}
        self.assertEqual((await self.client.post("/admin/v1/keys", json=key_body,
                                                 headers={"Idempotency-Key": key_headers["Idempotency-Key"]})).status_code, 403)
        forbidden_alias = await self.client.post("/admin/v1/keys", json={
            "name": "forbidden", "allowed_models": ["coding-other"]}, headers={
            **key_headers, "Idempotency-Key": "test-creation-seed-0002"})
        self.assertEqual(forbidden_alias.status_code, 403)
        issued = await self.client.post("/admin/v1/keys", json=key_body, headers=key_headers)
        self.assertEqual(issued.status_code, 201)
        self.assertTrue(issued.json()["key"].startswith("gw_"))
        replay = await self.client.post("/admin/v1/keys", json=key_body, headers=key_headers)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["id"], issued.json()["id"])
        self.assertNotIn("key", replay.json())
        conflict = await self.client.post("/admin/v1/keys", json={
            "name": "changed", "allowed_models": ["coding-main"]}, headers=key_headers)
        self.assertEqual(conflict.status_code, 409)
        expiring = self.store.create_key(first_account, "expiring", ["coding-main"],
                                         utcnow() + timedelta(days=1))
        listed = await self.client.get("/admin/v1/keys")
        self.assertEqual({key["id"] for key in listed.json()["data"]},
                         {first_key["id"], issued.json()["id"], expiring["id"]})
        self.assertEqual(listed.headers["cache-control"], "no-store")
        self.assertIsInstance(next(key["expires_at"] for key in listed.json()["data"]
                                       if key["id"] == expiring["id"]), str)
        self.assertTrue(all("key" not in key for key in listed.json()["data"]))
        issued_call = await self.client.post("/v1/chat/completions", json=body,
                                             headers={"Authorization": f"Bearer {issued.json()['key']}"})
        self.assertEqual(issued_call.status_code, 200)
        updated = await self.client.get("/admin/v1/usage/summary?currency=CNY")
        self.assertEqual(updated.json()["confirmed_amount"], "0.000180000000")
        self.assertEqual({bucket["group_key"] for bucket in updated.json()["buckets"]},
                         {first_key["id"], issued.json()["id"]})
        self.assertEqual((await self.client.delete("/admin/v1/session")).status_code, 403)
        self.assertEqual((await self.client.delete("/admin/v1/session", headers={
            "X-CSRF-Token": csrf})).status_code, 204)
        self.assertEqual((await self.client.get("/admin/v1/usage/summary?currency=CNY")).status_code, 401)


if __name__ == "__main__":
    unittest.main()
