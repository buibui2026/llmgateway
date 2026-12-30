"""D1 billing sample, replay, correction, and tenant isolation."""

import copy
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway.billing import (apply_usage_event, billing_summary, create_price_version,
                             normalize_chat_usage, normalize_messages_usage)
from gateway.store import LedgerEntry, Store


class BillingTests(unittest.TestCase):
    def test_messages_usage_separates_cache_and_rejects_unsupported_usage(self):
        raw = {"input_tokens": 10, "cache_read_input_tokens": 2,
               "cache_creation_input_tokens": 3, "output_tokens": 5}
        self.assertEqual(normalize_messages_usage(raw), {
            "input_uncached": 10, "input_cache_read": 2,
            "input_cache_write": 3, "output": 5})
        self.assertIsNone(normalize_messages_usage({**raw, "output_tokens": True}))
        self.assertIsNone(normalize_messages_usage({**raw, "server_tool_use": {"web_search_requests": 1}}))
        self.assertIsNone(normalize_messages_usage({**raw, "cache_creation": {
            "ephemeral_1h_input_tokens": 3}}))

    def test_chat_usage_cache_categories_are_exclusive(self):
        raw = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
               "prompt_cache_hit_tokens": 4, "prompt_cache_miss_tokens": 6}
        self.assertEqual(normalize_chat_usage(raw), {
            "input_uncached": 6, "input_cache_read": 4,
            "input_cache_write": 0, "output": 5})
        self.assertIsNone(normalize_chat_usage({**raw, "prompt_cache_miss_tokens": 10}))
        self.assertIsNone(normalize_chat_usage({**raw, "prompt_tokens_details": {"cached_tokens": 3}}))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(f"sqlite:///{Path(self.tmp.name) / 'ledger.db'}", "p" * 32)
        self.store.create_schema_for_tests()
        self.fixture = json.loads((Path(__file__).resolve().parents[1] /
                                   "examples/contracts/d1.json").read_text())
        price = self.fixture["example_prices"]
        create_price_version(self.store, price["id"], price["currency"], price["per_million"])
        create_price_version(self.store, "fixture_provider_cny_v1", price["currency"], price["per_million"])
        self.store.create_alias("coding-main")
        self.tenant = self.store.create_tenant("demo")
        self.account = self.store.create_account(self.tenant, "developer")
        self.dev = self.store.create_key(self.account, "dev", ["coding-main"])
        self.ci = self.store.create_key(self.account, "ci", ["coding-main"])
        self.events = []
        for source in self.fixture["usage_events"]:
            item = copy.deepcopy(source)
            key = self.ci if source["key_id"] == "key_ci" else self.dev
            request_id, attempt_id = self.store.start_attempt(
                self.store.resolve_key(key["key"]), "coding-main", "FIXTURE_MODEL")
            item.update(request_id=request_id, attempt_id=attempt_id,
                        tenant_id=self.tenant, account_id=self.account, key_id=key["id"])
            self.events.append(item)

    def tearDown(self):
        self.store.engine.dispose()
        self.tmp.cleanup()

    def test_fixture_totals_replay_and_pending(self):
        for event in self.events:
            self.assertEqual(apply_usage_event(self.store, event), "applied")
            self.assertEqual(apply_usage_event(self.store, event), "replayed")
        expected = self.fixture["expected_billing"]
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["by_key"][self.dev["id"]], expected["key_dev"])
        self.assertEqual(summary["by_key"][self.ci["id"]], expected["key_ci"])
        self.assertEqual(summary["confirmed_amount"], expected["account_total_confirmed"])
        self.assertEqual(summary["pending_attempt_count"], expected["pending_attempt_count"])
        with Session(self.store.engine) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(LedgerEntry)), 3)

    def test_revision_adjustment_and_identity_guard(self):
        first = self.events[0]
        self.assertEqual(apply_usage_event(self.store, first), "applied")
        changed = copy.deepcopy(first)
        changed["revision"] = 2
        changed["usage"]["output"] = 50
        changed["billable_amount"] = "0.002400000000"
        changed["provider_cost"] = "0.002400000000"
        self.assertEqual(apply_usage_event(self.store, changed), "applied")
        self.assertEqual(apply_usage_event(self.store, changed), "replayed")
        self.assertEqual(apply_usage_event(self.store, first), "stale")
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["confirmed_amount"], "0.002400000000")
        with Session(self.store.engine) as session:
            entries = list(session.scalars(select(LedgerEntry).order_by(LedgerEntry.revision)))
            self.assertEqual(entries[1].billable_delta, "-0.000400000000")
        conflict = copy.deepcopy(changed)
        conflict["usage"]["output"] = 60
        with self.assertRaises(ValueError):
            apply_usage_event(self.store, conflict)
        wrong_tenant = copy.deepcopy(changed)
        wrong_tenant["revision"] = 3
        wrong_tenant["tenant_id"] = "other"
        with self.assertRaises(ValueError):
            apply_usage_event(self.store, wrong_tenant)
        duplicate_attempt = copy.deepcopy(changed)
        duplicate_attempt["event_id"] = "different_event_id"
        duplicate_attempt["revision"] = 1
        with self.assertRaises(IntegrityError):
            apply_usage_event(self.store, duplicate_attempt)
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "confirmed_amount"], "0.002400000000")

    def test_pending_can_be_confirmed_once(self):
        pending = self.events[3]
        self.assertEqual(apply_usage_event(self.store, pending), "applied")
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "pending_attempt_count"], 1)
        confirmed = copy.deepcopy(pending)
        confirmed.update(revision=2, usage_status="confirmed", usage={
            "input_uncached": 500, "input_cache_read": 0,
            "input_cache_write": 0, "output": 100},
            provider_cost="0.001800000000", billable_amount="0.001800000000")
        self.assertEqual(apply_usage_event(self.store, confirmed), "applied")
        summary = billing_summary(self.store, self.tenant, self.account, "CNY")
        self.assertEqual(summary["pending_attempt_count"], 0)
        self.assertEqual(summary["confirmed_amount"], "0.001800000000")

    def test_request_price_snapshot_cannot_be_replaced(self):
        price = self.fixture["example_prices"]
        create_price_version(self.store, "alternative_cny", "CNY", price["per_million"])
        request_id, attempt_id = self.store.start_attempt(
            self.store.resolve_key(self.dev["key"]), "coding-main", "FIXTURE_MODEL",
            price["id"], "fixture_provider_cny_v1", "CNY")
        event = copy.deepcopy(self.events[0])
        event.update(event_id="wrong_price_event", request_id=request_id, attempt_id=attempt_id,
                     price_version="alternative_cny")
        with self.assertRaisesRegex(ValueError, "price snapshot"):
            apply_usage_event(self.store, event)


if __name__ == "__main__":
    unittest.main()
