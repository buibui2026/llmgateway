"""Identity isolation and durable fact tests against the same ORM schema."""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.store import AttemptFact, Store, VirtualKey, utcnow


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(f"sqlite:///{Path(self.tmp.name) / 'gateway.db'}", "p" * 32)
        self.store.create_schema_for_tests()
        self.store.create_alias("coding-main")
        self.store.create_alias("coding-alt")
        self.tenant_a = self.store.create_tenant("A")
        self.tenant_b = self.store.create_tenant("B")
        self.account_a = self.store.create_account(self.tenant_a, "dev")
        self.account_b = self.store.create_account(self.tenant_b, "dev")

    def tearDown(self):
        self.store.engine.dispose()
        self.tmp.cleanup()

    def test_isolation_grants_rotation_and_revocation(self):
        a = self.store.create_key(self.account_a, "laptop", ["coding-main"])
        b = self.store.create_key(self.account_b, "ci", ["coding-alt"])
        self.assertEqual(self.store.resolve_key(a["key"], "coding-main")["tenant_id"], self.tenant_a)
        self.assertIsNone(self.store.resolve_key(a["key"], "coding-alt"))
        self.assertIsNone(self.store.resolve_key(b["key"], "coding-main"))
        self.assertEqual(self.store.allowed_models(a["key"]), ["coding-main"])
        with Session(self.store.engine) as session:
            stored = session.get(VirtualKey, a["id"])
            self.assertNotEqual(stored.digest, a["key"])
            self.assertEqual(stored.prefix, a["prefix"])
        rotated = self.store.rotate_key(a["id"])
        self.assertIsNone(self.store.resolve_key(a["key"]))
        self.assertEqual(self.store.resolve_key(rotated["key"], "coding-main")["account_id"], self.account_a)
        stale_identity = self.store.resolve_key(rotated["key"], "coding-main")
        self.store.revoke_key(rotated["id"])
        self.assertIsNone(self.store.resolve_key(rotated["key"]))
        with self.assertRaises(ValueError):
            self.store.start_attempt(stale_identity, "coding-main", "model-A")
        self.assertIsNotNone(self.store.resolve_key(b["key"], "coding-alt"))

    def test_expiry_and_persisted_request_scope(self):
        expired = self.store.create_key(self.account_a, "old", ["coding-main"], utcnow() - timedelta(seconds=1))
        self.assertIsNone(self.store.resolve_key(expired["key"]))
        a = self.store.create_key(self.account_a, "new", ["coding-main"])
        b = self.store.create_key(self.account_b, "new", ["coding-main"])
        req_a, att_a = self.store.start_attempt(self.store.resolve_key(a["key"]), "coding-main", "model-A")
        req_b, att_b = self.store.start_attempt(self.store.resolve_key(b["key"]), "coding-main", "model-B")
        self.store.finish_attempt(req_a, att_a, "completed", {"prompt_tokens": 10})
        self.store.finish_attempt(req_b, att_b, "incomplete")
        self.assertEqual([r["request_id"] for r in self.store.list_requests(self.tenant_a)], [req_a])
        self.assertEqual([r["request_id"] for r in self.store.list_requests(self.tenant_b)], [req_b])
        with Session(self.store.engine) as session:
            attempt = session.scalar(select(AttemptFact).where(AttemptFact.id == att_a))
            self.assertEqual(attempt.usage_status, "confirmed")
            self.assertEqual(attempt.usage["prompt_tokens"], 10)
            pending = session.get(AttemptFact, att_b)
            self.assertEqual(pending.usage_status, "pending")


if __name__ == "__main__":
    unittest.main()
