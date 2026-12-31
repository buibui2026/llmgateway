"""Budget policy, threshold admission, and durable reservation behavior."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.billing import create_price_version
from gateway.budget import _window, set_budget_policy
from gateway.store import (AttemptFact, BudgetAlert, BudgetConfigurationError, BudgetExceeded,
                           BudgetPolicy, BudgetReservation, Store, utcnow)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(f"sqlite:///{Path(self.tmp.name) / 'budget.db'}", "p" * 32)
        self.store.create_schema_for_tests()
        self.store.create_alias("coding-main")
        create_price_version(self.store, "customer", "CNY", {"input_uncached": "2", "output": "8"})
        create_price_version(self.store, "provider", "CNY", {"input_uncached": "2", "output": "8"})
        self.tenant = self.store.create_tenant("budget")
        self.account = self.store.create_account(self.tenant, "dev")
        self.key = self.store.create_key(self.account, "laptop", ["coding-main"])
        self.other_key = self.store.create_key(self.account, "ci", ["coding-main"])
        self.identity = self.store.resolve_key(self.key["key"])
        self.other_identity = self.store.resolve_key(self.other_key["key"])

    def tearDown(self):
        self.store.engine.dispose()
        self.tmp.cleanup()

    def admit(self, identity=None, cap=10):
        return self.store.start_attempt(identity or self.identity, "coding-main", "mock-model",
                                        "customer", "provider", "CNY", budget_enabled=True,
                                        max_output_tokens=cap)

    def policy(self, scope, scope_id, limit):
        return set_budget_policy(self.store, scope, scope_id, "limited", "CNY", limit,
                                 "daily", "Asia/Shanghai")

    def test_budget_requires_explicit_tenant_and_bounded_output(self):
        with self.assertRaises(BudgetConfigurationError):
            self.admit()
        self.policy("tenant", self.tenant, "0.001")
        with self.assertRaises(BudgetConfigurationError):
            self.admit(cap=None)
        with self.assertRaises(BudgetConfigurationError):
            self.admit(cap=True)
        with Session(self.store.engine) as session:
            self.assertEqual(list(session.scalars(select(BudgetReservation))), [])

    def test_tenant_inflight_release_and_confirmed_spend(self):
        self.policy("tenant", self.tenant, "0.00012")
        request_id, attempt_id = self.admit()
        with Session(self.store.engine) as session:
            held = session.get(BudgetReservation, attempt_id)
            self.assertEqual(held.reserved_amount, "0.000080000000")
            self.assertIsNone(held.released_at)
        with self.assertRaises(BudgetExceeded):
            self.admit(self.other_identity)
        self.store.finish_attempt(request_id, attempt_id, "completed", {
            "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
        with Session(self.store.engine) as session:
            self.assertIsNotNone(session.get(BudgetReservation, attempt_id).released_at)
        with self.assertRaises(BudgetExceeded):
            self.admit(self.other_identity)
        self.policy("tenant", self.tenant, "0.00014")
        second_request, second_attempt = self.admit(self.other_identity)
        self.store.finish_attempt(second_request, second_attempt, "incomplete")

    def test_account_and_key_limits_and_inheritance(self):
        self.policy("tenant", self.tenant, "1")
        self.policy("account", self.account, "0")
        with self.assertRaisesRegex(BudgetExceeded, "account"):
            self.admit()
        with self.assertRaisesRegex(BudgetExceeded, "account"):
            self.admit()
        with Session(self.store.engine) as session:
            self.assertEqual(len(list(session.scalars(select(BudgetAlert)))), 1)
        set_budget_policy(self.store, "account", self.account, "inherit")
        self.policy("key", self.key["id"], "0")
        with self.assertRaisesRegex(BudgetExceeded, "key"):
            self.admit()
        request_id, attempt_id = self.admit(self.other_identity)
        self.store.finish_attempt(request_id, attempt_id, "incomplete")
        with Session(self.store.engine) as session:
            policy = session.scalar(select(BudgetPolicy).where(
                BudgetPolicy.scope_type == "account", BudgetPolicy.scope_id == self.account))
            self.assertEqual((policy.mode, policy.revision), ("inherit", 2))

    def test_recovery_releases_abandoned_reservation(self):
        self.policy("tenant", self.tenant, "0.00008")
        request_id, attempt_id = self.admit()
        with Session(self.store.engine) as session, session.begin():
            attempt = session.get(AttemptFact, attempt_id)
            attempt.created_at = utcnow() - timedelta(minutes=10)
            attempt.last_activity_at = attempt.created_at
        with self.assertRaises(BudgetExceeded):
            self.admit(self.other_identity)
        self.assertEqual(self.store.recover_abandoned_attempts(), [attempt_id])
        with Session(self.store.engine) as session:
            self.assertIsNotNone(session.get(BudgetReservation, attempt_id).released_at)
        next_request, next_attempt = self.admit(self.other_identity)
        self.store.finish_attempt(next_request, next_attempt, "incomplete")

    def test_heartbeat_prevents_recovery_of_active_long_request(self):
        self.policy("tenant", self.tenant, "1")
        request_id, attempt_id = self.admit()
        with Session(self.store.engine) as session, session.begin():
            attempt = session.get(AttemptFact, attempt_id)
            attempt.created_at = utcnow() - timedelta(minutes=10)
            attempt.last_activity_at = attempt.created_at
        self.assertTrue(self.store.heartbeat_attempt(attempt_id))
        self.assertEqual(self.store.recover_abandoned_attempts(), [])
        self.assertFalse(self.store.finish_attempt(request_id, attempt_id, "incomplete",
                                                  expected_status="started",
                                                  stale_before=utcnow() - timedelta(minutes=5)))
        self.store.finish_attempt(request_id, attempt_id, "completed")
        self.assertFalse(self.store.heartbeat_attempt(attempt_id))

    def test_daily_window_uses_local_midnight_across_dst(self):
        start, end = _window(datetime(2026, 3, 8, 12, tzinfo=timezone.utc),
                             "daily", "America/New_York")
        self.assertEqual((start, end),
                         (datetime(2026, 3, 8, 5, tzinfo=timezone.utc),
                          datetime(2026, 3, 9, 4, tzinfo=timezone.utc)))
        monthly = _window(datetime(2026, 12, 31, 20, tzinfo=timezone.utc),
                          "monthly", "Asia/Shanghai")
        self.assertEqual(monthly, (datetime(2026, 12, 31, 16, tzinfo=timezone.utc),
                                   datetime(2027, 1, 31, 16, tzinfo=timezone.utc)))


if __name__ == "__main__":
    unittest.main()
