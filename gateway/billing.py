"""Versioned usage snapshots and an append-only, idempotent billing ledger."""

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway.store import AttemptFact, LedgerEntry, PriceVersion, RequestFact, Store, UsageEvent, new_id, utcnow

UNITS = ("input_uncached", "input_cache_read", "input_cache_write", "output")
QUANTUM = Decimal("0.000000000001")
MILLION = Decimal(1000000)
ZERO = Decimal("0.000000000000")


def normalize_chat_usage(raw):
    """Return mutually exclusive token counts, or None when usage is uncertain."""
    if not isinstance(raw, dict):
        return None
    prompt, output = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
           for value in (prompt, output)):
        return None
    tool_use = raw.get("server_tool_use")
    if tool_use is not None and (not isinstance(tool_use, dict) or any(tool_use.values())):
        return None
    hit, miss = raw.get("prompt_cache_hit_tokens"), raw.get("prompt_cache_miss_tokens")
    if hit is not None or miss is not None:
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
               for value in (hit, miss)) or hit + miss != prompt:
            return None
        details = raw.get("prompt_tokens_details")
        if details is not None and (not isinstance(details, dict) or
                                    details.get("cached_tokens", hit) != hit):
            return None
    else:
        details = raw.get("prompt_tokens_details") or {}
        if not isinstance(details, dict):
            return None
        hit = details.get("cached_tokens", 0)
        if isinstance(hit, bool) or not isinstance(hit, int) or hit < 0 or hit > prompt:
            return None
        miss = prompt - hit
    total = raw.get("total_tokens")
    if total is not None and (isinstance(total, bool) or not isinstance(total, int)
                              or total != prompt + output):
        return None
    return {"input_uncached": miss, "input_cache_read": hit,
            "input_cache_write": 0, "output": output}


def normalize_messages_usage(raw):
    """Anthropic Messages counters are disjoint, unlike Chat prompt_tokens."""
    if not isinstance(raw, dict):
        return None
    names = ("input_tokens", "cache_read_input_tokens",
             "cache_creation_input_tokens", "output_tokens")
    values = [raw.get(names[0]), raw.get(names[1], 0),
              raw.get(names[2], 0), raw.get(names[3])]
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
           for value in values):
        return None
    tool_use = raw.get("server_tool_use")
    if tool_use is not None and (not isinstance(tool_use, dict) or any(tool_use.values())):
        return None
    cache_creation = raw.get("cache_creation")
    if cache_creation is not None and (not isinstance(cache_creation, dict)
                                       or any(cache_creation.values())):
        return None
    return dict(zip(("input_uncached", "input_cache_read", "input_cache_write", "output"), values))


def normalize_responses_usage(raw):
    """Responses input_tokens includes cache reads and writes; output includes reasoning."""
    if not isinstance(raw, dict):
        return None
    prompt, output = raw.get("input_tokens"), raw.get("output_tokens")
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
           for value in (prompt, output)):
        return None
    details = raw.get("input_tokens_details") or {}
    if not isinstance(details, dict):
        return None
    read = details.get("cached_tokens", 0)
    write = details.get("cache_write_tokens", 0)
    if (any(isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (read, write)) or read + write > prompt):
        return None
    write_details = details.get("cache_write_tokens_details")
    if write_details is not None and (not isinstance(write_details, dict)
                                      or any(write_details.values())):
        return None
    tool_use = raw.get("server_tool_use")
    if tool_use is not None and (not isinstance(tool_use, dict) or any(tool_use.values())):
        return None
    total = raw.get("total_tokens")
    if total is not None and (isinstance(total, bool) or not isinstance(total, int)
                              or total != prompt + output):
        return None
    return {"input_uncached": prompt - read - write, "input_cache_read": read,
            "input_cache_write": write, "output": output}


def amount_string(value: Decimal) -> str:
    return format(value.quantize(QUANTUM, rounding=ROUND_HALF_EVEN), ".12f")


def validate_rates(rates: Dict[str, str]):
    if not isinstance(rates, dict) or not rates or set(rates) - set(UNITS):
        raise ValueError("Invalid price categories")
    for rate in rates.values():
        if not isinstance(rate, str):
            raise ValueError("Prices must be decimal strings")
        try:
            number = Decimal(rate)
        except (InvalidOperation, TypeError):
            raise ValueError("Invalid price")
        if not number.is_finite() or number < 0:
            raise ValueError("Invalid price")


def create_price_version(store: Store, price_id: str, currency: str, rates: Dict[str, str]):
    validate_rates(rates)
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Invalid currency")
    with Session(store.engine) as session, session.begin():
        session.add(PriceVersion(id=price_id, currency=currency, rates=rates))


def price_usage(usage: dict, rates: dict) -> str:
    if not isinstance(usage, dict) or set(usage) != set(UNITS):
        raise ValueError("Invalid usage categories")
    validate_rates(rates)
    total = Decimal(0)
    for unit in UNITS:
        count = usage[unit]
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("Confirmed usage must contain nonnegative integers")
        if count and unit not in rates:
            raise ValueError("Missing price for used category")
        total += Decimal(count) * Decimal(rates.get(unit, "0")) / MILLION
    return amount_string(total)


def _fingerprint(event: dict) -> str:
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def apply_usage_event(store: Store, event: dict) -> str:
    """Return applied/replayed/stale. Conflicting revisions fail without changing money."""
    required = {"event_id", "revision", "request_id", "attempt_id", "tenant_id", "account_id",
                "key_id", "currency", "price_version", "provider_price_version",
                "usage_status", "usage"}
    if not required <= set(event) or not isinstance(event["event_id"], str) or not event["event_id"]:
        raise ValueError("Incomplete usage event")
    if isinstance(event["revision"], bool) or not isinstance(event["revision"], int) or event["revision"] < 1:
        raise ValueError("Invalid revision")
    if event["usage_status"] not in {"confirmed", "pending"}:
        raise ValueError("Invalid usage status")
    fingerprint = _fingerprint(event)
    for retry in range(3):
        try:
            return _apply_once(store, event, fingerprint)
        except IntegrityError:
            if retry == 2:
                raise
    raise RuntimeError("Usage event could not be applied")


def _apply_once(store: Store, event: dict, fingerprint: str) -> str:
    with Session(store.engine) as session, session.begin():
        return _apply_in_session(session, event, fingerprint)


def _apply_in_session(session: Session, event: dict, fingerprint: str) -> str:
    request = session.get(RequestFact, event["request_id"])
    attempt = session.get(AttemptFact, event["attempt_id"])
    if request is None or attempt is None or attempt.request_id != request.id:
        raise ValueError("Unknown request or attempt")
    if (request.tenant_id, request.account_id, request.key_id) != (
            event["tenant_id"], event["account_id"], event["key_id"]):
        raise ValueError("Usage identity does not match request")
    if event.get("model_alias", request.model_alias) != request.model_alias:
        raise ValueError("Usage alias does not match request")
    if event.get("upstream_model", attempt.upstream_model) != attempt.upstream_model:
        raise ValueError("Usage model does not match attempt")
    if (request.price_version and event["price_version"] != request.price_version or
            request.provider_price_version and
            event["provider_price_version"] != request.provider_price_version or
            request.currency and event["currency"] != request.currency or
            request.pricing_tier and event.get("pricing_tier") != request.pricing_tier):
        raise ValueError("Usage price snapshot does not match request")
    prior = session.get(UsageEvent, event["event_id"], with_for_update=True)
    if prior is not None:
        stable = ("request_id", "attempt_id", "tenant_id", "account_id", "key_id", "currency",
                  "price_version", "provider_price_version")
        if any(getattr(prior, key) != event[key] for key in stable):
            raise ValueError("Event identity or price version changed")
        if event["revision"] < prior.revision:
            return "stale"
        if event["revision"] == prior.revision:
            if fingerprint != prior.payload_hash:
                raise ValueError("Conflicting usage event revision")
            return "replayed"
        if prior.usage_status == "confirmed" and event["usage_status"] == "pending":
            raise ValueError("Confirmed usage cannot revert to pending")
    customer_price = session.get(PriceVersion, event["price_version"])
    provider_price = session.get(PriceVersion, event["provider_price_version"])
    if (customer_price is None or provider_price is None or
            customer_price.currency != event["currency"] or
            provider_price.currency != event["currency"]):
        raise ValueError("Unknown or mismatched price version")
    if event["usage_status"] == "confirmed":
        billable = price_usage(event["usage"], customer_price.rates)
        cost = price_usage(event["usage"], provider_price.rates)
    else:
        if not isinstance(event["usage"], dict) or set(event["usage"]) != set(UNITS):
            raise ValueError("Invalid pending usage")
        if any(value is not None and (isinstance(value, bool) or not isinstance(value, int)
                                      or value < 0) for value in event["usage"].values()):
            raise ValueError("Invalid pending usage")
        billable = cost = None
    for field, calculated in (("billable_amount", billable), ("provider_cost", cost)):
        if field in event and event[field] != calculated:
            raise ValueError("Usage amount does not match price version")
    old_billable = Decimal(prior.billable_amount) if prior and prior.billable_amount else ZERO
    old_cost = Decimal(prior.provider_cost) if prior and prior.provider_cost else ZERO
    if prior is None:
        prior = UsageEvent(event_id=event["event_id"], revision=event["revision"],
                           request_id=request.id, attempt_id=attempt.id,
                           tenant_id=request.tenant_id, account_id=request.account_id,
                           key_id=request.key_id, currency=event["currency"],
                           price_version=event["price_version"],
                           provider_price_version=event["provider_price_version"],
                           usage_status=event["usage_status"], usage=event["usage"],
                           billable_amount=billable, provider_cost=cost,
                           payload_hash=fingerprint)
        session.add(prior)
        session.flush()
    else:
        prior.revision = event["revision"]
        prior.usage_status = event["usage_status"]
        prior.usage = event["usage"]
        prior.billable_amount = billable
        prior.provider_cost = cost
        prior.payload_hash = fingerprint
        prior.updated_at = utcnow()
    if event["usage_status"] == "confirmed":
        session.add(LedgerEntry(id=new_id("led"), event_id=event["event_id"],
                                revision=event["revision"], tenant_id=request.tenant_id,
                                account_id=request.account_id, key_id=request.key_id,
                                currency=event["currency"],
                                billable_delta=amount_string(Decimal(billable) - old_billable),
                                provider_cost_delta=amount_string(Decimal(cost) - old_cost)))
    return "applied"

def billing_summary(store: Store, tenant_id: str, account_id: str, currency: str) -> dict:
    """Caller must already be authorized for this tenant/account scope."""
    with Session(store.engine) as session:
        keys = session.execute(select(LedgerEntry.key_id, LedgerEntry.billable_delta).where(
            LedgerEntry.tenant_id == tenant_id, LedgerEntry.account_id == account_id,
            LedgerEntry.currency == currency))
        totals = {}
        for key_id, delta in keys:
            totals[key_id] = totals.get(key_id, ZERO) + Decimal(delta)
        pending = session.scalar(select(func.count()).select_from(UsageEvent).where(
            UsageEvent.tenant_id == tenant_id, UsageEvent.account_id == account_id,
            UsageEvent.currency == currency, UsageEvent.usage_status == "pending")) or 0
        usage_by_key = {}
        snapshots = session.scalars(select(UsageEvent).where(
            UsageEvent.tenant_id == tenant_id, UsageEvent.account_id == account_id,
            UsageEvent.currency == currency, UsageEvent.usage_status == "confirmed"))
        for event in snapshots:
            counts = usage_by_key.setdefault(event.key_id, {unit: 0 for unit in UNITS})
            for unit in UNITS:
                counts[unit] += event.usage[unit]
        buckets = [{"group_key": key, **usage_by_key.get(key, {unit: 0 for unit in UNITS}),
                    "confirmed_amount": amount_string(totals.get(key, ZERO))}
                   for key in sorted(set(totals) | set(usage_by_key))]
        return {"currency": currency, "confirmed_amount": amount_string(sum(totals.values(), ZERO)),
                "pending_attempt_count": pending,
                "by_key": {key: amount_string(value) for key, value in totals.items()},
                "buckets": buckets}
