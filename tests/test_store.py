"""Identity isolation and durable fact tests against the same ORM schema."""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gateway.billing import billing_summary, create_price_version
from gateway.store import (AttemptFact, BillingConfigurationError, LedgerEntry,
                           RequestFact, Store, UsageEvent, VirtualKey, utcnow)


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

    def test_recovery_is_pending_and_late_usage_adjusts_once(self):
        rates = {"input_uncached": "2", "output": "8"}
        create_price_version(self.store, "customer", "CNY", rates)
        create_price_version(self.store, "provider", "CNY", rates)
        key = self.store.create_key(self.account_a, "recover", ["coding-main"])
        request_id, attempt_id = self.store.start_attempt(
            self.store.resolve_key(key["key"]), "coding-main", "mock-model",
            "customer", "provider", "CNY")
        with Session(self.store.engine) as session, session.begin():
            attempt = session.get(AttemptFact, attempt_id)
            attempt.created_at = utcnow() - timedelta(minutes=10)
            attempt.last_activity_at = attempt.created_at
        self.assertEqual(self.store.recover_abandoned_attempts(), [attempt_id])
        self.assertEqual(self.store.recover_abandoned_attempts(), [])
        with Session(self.store.engine) as session:
            attempt = session.get(AttemptFact, attempt_id)
            event = session.get(UsageEvent, f"usage_{attempt_id}")
            self.assertEqual((attempt.status, attempt.usage_status), ("incomplete", "pending"))
            self.assertEqual((event.revision, event.usage_status), (1, "pending"))
            self.assertEqual(session.scalar(select(func.count()).select_from(LedgerEntry)), 0)
        self.assertEqual(billing_summary(self.store, self.tenant_a, self.account_a, "CNY")[
            "pending_attempt_count"], 1)
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        self.store.finish_attempt(request_id, attempt_id, "completed", usage)
        self.store.finish_attempt(request_id, attempt_id, "completed", usage)
        with Session(self.store.engine) as session:
            event = session.get(UsageEvent, f"usage_{attempt_id}")
            self.assertEqual((event.revision, event.usage_status), (2, "confirmed"))
            self.assertEqual(session.scalar(select(func.count()).select_from(LedgerEntry)), 1)
        summary = billing_summary(self.store, self.tenant_a, self.account_a, "CNY")
        self.assertEqual(summary["pending_attempt_count"], 0)
        self.assertEqual(summary["confirmed_amount"], "0.000060000000")

    def test_price_schedule_boundary_and_fail_closed(self):
        create_price_version(self.store, "account-offpeak", "CNY", {"input_uncached": "1"})
        create_price_version(self.store, "provider-offpeak", "CNY", {"input_uncached": "1"})
        create_price_version(self.store, "account-peak", "CNY", {"input_uncached": "2"})
        create_price_version(self.store, "provider-peak", "CNY", {"input_uncached": "2"})
        now = utcnow()
        first = self.store.publish_price_schedule("coding-main", "mock-model", "deepseek",
                                                  "offpeak", "CNY", now - timedelta(hours=1), now,
                                                  "account-offpeak", "provider-offpeak", "test-source")
        self.assertEqual(first, self.store.publish_price_schedule(
            "coding-main", "mock-model", "deepseek", "offpeak", "CNY",
            now - timedelta(hours=1), now, "account-offpeak", "provider-offpeak", "test-source"))
        second = self.store.publish_price_schedule("coding-main", "mock-model", "deepseek",
                                                   "peak", "CNY", now, now + timedelta(hours=1),
                                                   "account-peak", "provider-peak", "test-source")
        key = self.store.create_key(self.account_a, "price-test", ["coding-main"])
        identity = self.store.resolve_key(key["key"])
        old_request, _ = self.store.start_attempt(identity, "coding-main", "mock-model",
                                                   scheduled=True, at_time=now - timedelta(seconds=1))
        new_request, _ = self.store.start_attempt(identity, "coding-main", "mock-model",
                                                   scheduled=True, at_time=now)
        with Session(self.store.engine) as session:
            old = session.get(RequestFact, old_request)
            new = session.get(RequestFact, new_request)
            self.assertEqual((old.price_schedule_id, old.price_version), (first, "account-offpeak"))
            self.assertEqual((new.price_schedule_id, new.price_version,
                              new.pricing_tier), (second, "account-peak", "peak"))
        with self.assertRaises(BillingConfigurationError):
            self.store.start_attempt(identity, "coding-main", "mock-model",
                                     scheduled=True, at_time=now + timedelta(hours=2))
        with self.assertRaises(BillingConfigurationError):
            self.store.publish_price_schedule("coding-main", "mock-model", "deepseek", "bad",
                                              "CNY", now, now + timedelta(minutes=5),
                                              "account-peak", "provider-peak", "test-source")


if __name__ == "__main__":
    unittest.main()
