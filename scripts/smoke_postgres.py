"""Run migrations and storage checks in a dedicated PostgreSQL *_test database."""

import os
import secrets
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy import func, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import billing_summary, create_price_version
from gateway.budget import list_budget_alerts, set_budget_policy
from gateway.providers.deepseek_pricing import price_windows
from gateway.store import (AttemptFact, BudgetAlert, BudgetExceeded, BudgetReservation,
                           RequestFact, Store, UsageEvent, utcnow)


def main():
    database_url = os.getenv("GATEWAY_DATABASE_URL", "")
    if not database_url:
        raise SystemExit("GATEWAY_DATABASE_URL is required")
    url = make_url(database_url)
    if not url.drivername.startswith("postgresql") or not (url.database or "").endswith("_test"):
        raise SystemExit("GATEWAY_DATABASE_URL must point to a dedicated PostgreSQL *_test database")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                   check=True, capture_output=True)
    store = Store(database_url, secrets.token_urlsafe(48))
    suffix = secrets.token_hex(4)
    customer, provider, alias = ("pg_customer_" + suffix, "pg_provider_" + suffix,
                                 "pg_alias_" + suffix)
    rates = {"input_uncached": "2", "output": "8"}
    create_price_version(store, customer, "CNY", rates)
    create_price_version(store, provider, "CNY", rates)
    store.create_alias(alias)
    channel = store.create_channel("test-provider", "https://example.test/chat/completions",
                                   "TEST_PROVIDER_KEY")
    route = store.create_route(alias, channel, "mock-model")
    tenant = store.create_tenant("postgres-smoke")
    account = store.create_account(tenant, "postgres-smoke")
    store.create_key(account, "bootstrap", [alias])
    password = secrets.token_urlsafe(24)
    username = "pg-user-" + suffix
    store.create_admin_user(account, username, password)
    identity = store.login_admin(username, password)
    assert identity and identity["account_id"] == account
    issued = store.create_account_key(account, "issued", [alias], secrets.token_urlsafe(24))
    moment = utcnow()
    schedule_id = store.publish_price_schedule(
        alias, "mock-model", "test-provider", "test-tier", "CNY",
        moment - timedelta(minutes=5), moment + timedelta(minutes=5),
        customer, provider, "postgres-smoke-source")
    request_id, attempt_id = store.start_attempt(
        store.resolve_key(issued["key"]), alias, "mock-model", scheduled=True,
        route_id=route, provider_type="test-provider")
    with Session(store.engine) as session:
        request = session.get(RequestFact, request_id)
        assert request.price_schedule_id == schedule_id and request.route_id == route
    with Session(store.engine) as session, session.begin():
        attempt = session.get(AttemptFact, attempt_id)
        attempt.created_at = utcnow() - timedelta(minutes=10)
        attempt.last_activity_at = attempt.created_at
    assert store.recover_abandoned_attempts() == [attempt_id]
    assert billing_summary(store, tenant, account, "CNY")["pending_attempt_count"] == 1
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    store.finish_attempt(request_id, attempt_id, "completed", usage)
    store.finish_attempt(request_id, attempt_id, "completed", usage)
    summary = billing_summary(store, tenant, account, "CNY")
    with Session(store.engine) as session:
        event = session.get(UsageEvent, f"usage_{attempt_id}")
        assert event.revision == 2 and event.usage_status == "confirmed"
    assert summary["confirmed_amount"] == "0.000060000000"
    assert summary["pending_attempt_count"] == 0
    real_alias = "pg_deepseek_" + suffix
    store.create_alias(real_alias)
    real_channel = store.create_channel("deepseek", "https://api.deepseek.com/chat/completions",
                                        "DEEPSEEK_API_KEY")
    real_route = store.create_route(real_alias, real_channel, "deepseek-flash")
    real_tenant = store.create_tenant("price-calendar-smoke")
    real_account = store.create_account(real_tenant, "price-calendar-smoke")
    real_key = store.create_key(real_account, "price-calendar-smoke", [real_alias])
    rates_by_tier = {
        "offpeak": {"input_uncached": "1", "input_cache_read": "0.02", "output": "4"},
        "peak": {"input_uncached": "2", "input_cache_read": "0.04", "output": "8"},
    }
    versions = {}
    for tier, rates in rates_by_tier.items():
        account_version = f"pg_{tier}_account_{suffix}"
        provider_version = f"pg_{tier}_provider_{suffix}"
        create_price_version(store, account_version, "CNY", rates)
        create_price_version(store, provider_version, "CNY", rates)
        versions[tier] = (account_version, provider_version)
    holiday_dates = {date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)}
    for window in price_windows(date(2026, 12, 30), date(2027, 1, 8),
                                holiday_dates, date(2026, 12, 30), date(2027, 1, 8)):
        account_version, provider_version = versions[window.pricing_tier]
        store.publish_price_schedule(real_alias, "deepseek-flash", "deepseek",
                                     window.pricing_tier, "CNY", window.starts_at,
                                     window.ends_at, account_version, provider_version,
                                     "DeepSeek pricing and State Council holidays, checked 2026-12-30")
    sample_usage = {"prompt_tokens": 2000000, "completion_tokens": 1000000,
                    "total_tokens": 3000000, "prompt_cache_hit_tokens": 1000000,
                    "prompt_cache_miss_tokens": 1000000}
    for when, expected in ((datetime(2026, 12, 31, 2, tzinfo=timezone.utc),
                            "10.040000000000"),
                           (datetime(2027, 1, 1, 2, tzinfo=timezone.utc),
                            "5.020000000000")):
        request_id, attempt_id = store.start_attempt(
            store.resolve_key(real_key["key"]), real_alias, "deepseek-flash",
            scheduled=True, at_time=when, route_id=real_route, provider_type="deepseek")
        store.finish_attempt(request_id, attempt_id, "completed", sample_usage)
        with Session(store.engine) as session:
            event = session.get(UsageEvent, f"usage_{attempt_id}")
            assert event.billable_amount == expected and event.provider_cost == expected
    assert billing_summary(store, real_tenant, real_account, "CNY")[
        "confirmed_amount"] == "15.060000000000"
    messages_alias = "pg_messages_" + suffix
    store.create_alias(messages_alias)
    messages_channel = store.create_channel(
        "test-provider", "https://example.test/v1/messages", "TEST_PROVIDER_KEY",
        auth_mode="x-api-key")
    messages_route = store.create_route(messages_alias, messages_channel, "mock-messages",
                                        protocol="anthropic_messages")
    messages_key = store.create_key(account, "messages", [messages_alias])
    message_request, message_attempt = store.start_attempt(
        store.resolve_key(messages_key["key"]), messages_alias, "mock-messages",
        customer, provider, "CNY", route_id=messages_route,
        provider_type="test-provider", entry_protocol="anthropic_messages")
    store.finish_attempt(message_request, message_attempt, "completed",
                         {"input_tokens": 10, "output_tokens": 5})
    with Session(store.engine) as session:
        request = session.get(RequestFact, message_request)
        event = session.get(UsageEvent, f"usage_{message_attempt}")
        assert request.entry_protocol == "anthropic_messages" and request.route_id == messages_route
        assert event.billable_amount == "0.000060000000"
    bridge_request, bridge_attempt = store.start_attempt(
        store.resolve_key(messages_key["key"]), messages_alias, "mock-messages",
        customer, provider, "CNY", route_id=messages_route,
        provider_type="test-provider", entry_protocol="openai_chat",
        upstream_protocol="anthropic_messages")
    store.finish_attempt(bridge_request, bridge_attempt, "completed",
                         {"input_tokens": 10, "output_tokens": 5})
    with Session(store.engine) as session:
        request = session.get(RequestFact, bridge_request)
        event = session.get(UsageEvent, f"usage_{bridge_attempt}")
        assert request.entry_protocol == "openai_chat"
        assert request.upstream_protocol == "anthropic_messages"
        assert event.billable_amount == "0.000060000000"
    responses_alias = "pg_responses_" + suffix
    store.create_alias(responses_alias)
    responses_channel = store.create_channel(
        "test-provider", "https://example.test/v1/responses", "TEST_PROVIDER_KEY")
    responses_route = store.create_route(responses_alias, responses_channel, "mock-responses",
                                         protocol="openai_responses")
    responses_key = store.create_key(account, "responses", [responses_alias])
    responses_request, responses_attempt = store.start_attempt(
        store.resolve_key(responses_key["key"]), responses_alias, "mock-responses",
        customer, provider, "CNY", route_id=responses_route,
        provider_type="test-provider", entry_protocol="openai_responses")
    store.finish_attempt(responses_request, responses_attempt, "completed",
                         {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
    with Session(store.engine) as session:
        request = session.get(RequestFact, responses_request)
        event = session.get(UsageEvent, f"usage_{responses_attempt}")
        assert request.entry_protocol == "openai_responses"
        assert request.route_id == responses_route
        assert event.billable_amount == "0.000060000000"
    budget_tenant = store.create_tenant("budget-smoke")
    budget_account = store.create_account(budget_tenant, "budget-smoke")
    budget_keys = [store.create_key(budget_account, f"budget-{index}", [alias])
                   for index in range(2)]
    set_budget_policy(store, "tenant", budget_tenant, "limited", "CNY",
                      "0.00008", "daily", "Asia/Shanghai")
    barrier = threading.Barrier(2)

    def admit_budget(key):
        barrier.wait(timeout=10)
        try:
            return store.start_attempt(store.resolve_key(key["key"]), alias, "mock-model",
                                       customer, provider, "CNY", budget_enabled=True,
                                       max_output_tokens=10)
        except BudgetExceeded:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(admit_budget, budget_keys))
    accepted = [result for result in results if result is not None]
    assert len(accepted) == 1 and results.count(None) == 1
    with Session(store.engine) as session:
        held = session.get(BudgetReservation, accepted[0][1])
        assert held is not None and held.released_at is None
    loser = budget_keys[results.index(None)]
    for _ in range(2):
        try:
            store.start_attempt(store.resolve_key(loser["key"]), alias, "mock-model",
                                customer, provider, "CNY", budget_enabled=True,
                                max_output_tokens=10)
            raise AssertionError("Expected budget denial")
        except BudgetExceeded:
            pass
    with Session(store.engine) as session:
        assert session.scalar(select(func.count()).select_from(BudgetAlert).where(
            BudgetAlert.scope_id == budget_tenant)) == 1
    user_actor = {"role": "user", "tenant_id": budget_tenant,
                  "account_id": budget_account}
    user_alerts, cursor = list_budget_alerts(store, user_actor)
    assert len(user_alerts) == 1 and cursor is None
    assert user_alerts[0]["scope_id"] == budget_tenant and "limit" not in user_alerts[0]
    admin_alerts, _ = list_budget_alerts(store, {**user_actor, "role": "tenant_admin"})
    assert len(admin_alerts) == 1 and admin_alerts[0]["limit"] == "0.00008"
    foreign_alerts, _ = list_budget_alerts(store, {"role": "user", "tenant_id": tenant,
                                                    "account_id": account})
    assert foreign_alerts == []
    with Session(store.engine) as session, session.begin():
        session.get(AttemptFact, accepted[0][1]).last_activity_at = utcnow() - timedelta(minutes=10)
    assert store.heartbeat_attempt(accepted[0][1])
    assert accepted[0][1] not in store.recover_abandoned_attempts()
    store.finish_attempt(*accepted[0], "incomplete")
    with Session(store.engine) as session:
        assert session.get(BudgetReservation, accepted[0][1]).released_at is not None
    print("PostgreSQL migration, three routes, recovery, replay, CNY pricing and concurrent budget: passed")


if __name__ == "__main__":
    main()
