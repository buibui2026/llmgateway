"""Database-backed HTTP behavior, including a real schema migration."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gateway.app import app, get_store
from gateway.billing import billing_summary, create_price_version
from gateway.store import AttemptFact, LedgerEntry, Store, UsageEvent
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
            "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
            "GATEWAY_BILLING_CURRENCY")}
        os.environ.update({"GATEWAY_DATABASE_URL": cls.database_url, "GATEWAY_KEY_PEPPER": "p" * 32,
                           "GATEWAY_UPSTREAM_URL": f"http://127.0.0.1:{cls.server.server_port}/chat/completions",
                           "GATEWAY_UPSTREAM_MODEL": "mock-model", "DEEPSEEK_API_KEY": "test-only-key",
                           "GATEWAY_UPSTREAM_EXTRA_BODY": "{}",
                           "GATEWAY_BILLING_PRICE_VERSION": "test_account_v1",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "test_provider_v1",
                           "GATEWAY_BILLING_CURRENCY": "CNY"})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        cls.store = Store(cls.database_url, "p" * 32)
        rates = {"input_uncached": "2.000000000000", "output": "8.000000000000"}
        create_price_version(cls.store, "test_account_v1", "CNY", rates)
        create_price_version(cls.store, "test_provider_v1", "CNY", rates)
        cls.store.create_alias("coding-main")
        cls.store.create_alias("coding-other")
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
        FakeUpstream.omit_usage = False

    async def asyncTearDown(self):
        await self.client.aclose()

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


if __name__ == "__main__":
    unittest.main()
