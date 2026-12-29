"""Database-backed HTTP behavior, including a real schema migration."""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from gateway.app import app, get_store
from gateway.store import AttemptFact, Store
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
            "GATEWAY_UPSTREAM_MODEL", "DEEPSEEK_API_KEY", "GATEWAY_UPSTREAM_EXTRA_BODY")}
        os.environ.update({"GATEWAY_DATABASE_URL": cls.database_url, "GATEWAY_KEY_PEPPER": "p" * 32,
                           "GATEWAY_UPSTREAM_URL": f"http://127.0.0.1:{cls.server.server_port}/chat/completions",
                           "GATEWAY_UPSTREAM_MODEL": "mock-model", "DEEPSEEK_API_KEY": "test-only-key",
                           "GATEWAY_UPSTREAM_EXTRA_BODY": "{}"})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        cls.store = Store(cls.database_url, "p" * 32)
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


if __name__ == "__main__":
    unittest.main()
