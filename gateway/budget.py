"""Currency-specific threshold budgets with durable in-flight output reservations."""

import re
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway.billing import price_usage
from gateway.store import (Account, AdminCredential, AuditEvent, BudgetAlert, BudgetConfigurationError,
                           BudgetExceeded, BudgetPolicy, BudgetReservation, BudgetSubjectUnavailable, KeyGrant,
                           LedgerEntry, PriceVersion, RevisionConflict, Tenant, VirtualKey,
                           new_id, utcnow)

MAX_OUTPUT_TOKENS = 10000000
logger = logging.getLogger(__name__)


def valid_output_cap(value):
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_OUTPUT_TOKENS


def _subject_tenant(session, scope_type, subject):
    if scope_type == "tenant":
        return subject.id
    if scope_type == "account":
        return subject.tenant_id
    account = session.get(Account, subject.account_id)
    return account.tenant_id if account else None


def _allowed(session, scope_type, subject, actor, write=False):
    if actor is None:
        return True
    role = actor.get("role")
    if role == "platform_admin":
        return True
    tenant_id = _subject_tenant(session, scope_type, subject)
    if role == "tenant_admin":
        return (scope_type != "tenant" or not write) and tenant_id == actor.get("tenant_id")
    if role == "user" and not write:
        return (scope_type == "account" and subject.id == actor.get("account_id")
                or scope_type == "key" and subject.account_id == actor.get("account_id"))
    return False


def _policy_dict(policy, scope_type):
    if policy is None:
        return None if scope_type == "tenant" else {"mode": "inherit"}
    if policy.mode == "inherit":
        return {"mode": "inherit"}
    return {"mode": "limited", "currency": policy.currency,
            "limit": policy.limit_amount, "period": policy.period,
            "timezone": policy.timezone}


def _utc_timestamp(value):
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _resource_dict(session, scope_type, subject):
    policy = session.scalar(select(BudgetPolicy).where(
        BudgetPolicy.scope_type == scope_type, BudgetPolicy.scope_id == subject.id))
    result = {"id": subject.id, "revision": subject.revision,
              "status": subject.status, "budget": _policy_dict(policy, scope_type)}
    if scope_type == "tenant":
        result["name"] = subject.name
    elif scope_type == "account":
        credential = session.get(AdminCredential, subject.id)
        result.update({"name": subject.name, "tenant_id": subject.tenant_id,
                       "username": credential.username if credential else None,
                       "role": credential.role if credential else None})
    else:
        result.update({"name": subject.name, "account_id": subject.account_id,
                       "prefix": subject.prefix, "expires_at": subject.expires_at,
                       "allowed_models": sorted(session.scalars(select(KeyGrant.alias_id).where(
                           KeyGrant.key_id == subject.id)))})
    return result


def get_budget_resource(store, scope_type, scope_id, actor):
    model = {"tenant": Tenant, "account": Account, "key": VirtualKey}[scope_type]
    with Session(store.engine) as session:
        subject = session.get(model, scope_id)
        if subject is None or not _allowed(session, scope_type, subject, actor):
            return None
        return _resource_dict(session, scope_type, subject)


def list_budget_resources(store, scope_type, actor, limit=20, cursor=None, account_id=None):
    if not 1 <= limit <= 100 or scope_type not in ("tenant", "account", "key"):
        raise ValueError("Invalid budget resource list")
    role = actor.get("role")
    if role not in ("user", "tenant_admin", "platform_admin"):
        raise PermissionError("Unknown management role")
    if scope_type == "tenant" and role != "platform_admin":
        raise PermissionError("Platform role required")
    model = {"tenant": Tenant, "account": Account, "key": VirtualKey}[scope_type]
    with Session(store.engine) as session:
        query = select(model)
        if scope_type == "account":
            if role == "tenant_admin":
                query = query.where(Account.tenant_id == actor["tenant_id"])
            elif role == "user":
                query = query.where(Account.id == actor["account_id"])
        elif scope_type == "key":
            if role == "tenant_admin":
                query = query.join(Account, VirtualKey.account_id == Account.id).where(
                    Account.tenant_id == actor["tenant_id"])
            elif role == "user":
                query = query.where(VirtualKey.account_id == actor["account_id"])
            if account_id:
                query = query.where(VirtualKey.account_id == account_id)
        if cursor:
            if session.scalar(query.where(model.id == cursor).with_only_columns(model.id)) is None:
                raise ValueError("Invalid resource cursor")
            query = query.where(model.id > cursor)
        rows = list(session.scalars(query.order_by(model.id).limit(limit + 1)))
        return ([_resource_dict(session, scope_type, row) for row in rows[:limit]],
                rows[limit - 1].id if len(rows) > limit else None)


def list_budget_alerts(store, actor, limit=20, cursor=None):
    """Return durable threshold notices within the management session's scope."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Invalid alert list limit")
    role = actor.get("role")
    if role not in ("user", "tenant_admin", "platform_admin"):
        raise PermissionError("Unknown management role")
    with Session(store.engine) as session:
        query = select(BudgetAlert)
        if role != "platform_admin":
            tenant_id = actor["tenant_id"]
            account_id = actor["account_id"]
            if role == "tenant_admin":
                account_ids = select(Account.id).where(Account.tenant_id == tenant_id)
                key_ids = select(VirtualKey.id).join(
                    Account, VirtualKey.account_id == Account.id).where(
                        Account.tenant_id == tenant_id)
                scope = or_(
                    and_(BudgetAlert.scope_type == "tenant", BudgetAlert.scope_id == tenant_id),
                    and_(BudgetAlert.scope_type == "account",
                         BudgetAlert.scope_id.in_(account_ids)),
                    and_(BudgetAlert.scope_type == "key", BudgetAlert.scope_id.in_(key_ids)))
            else:
                key_ids = select(VirtualKey.id).where(VirtualKey.account_id == account_id)
                scope = or_(
                    and_(BudgetAlert.scope_type == "tenant", BudgetAlert.scope_id == tenant_id),
                    and_(BudgetAlert.scope_type == "account", BudgetAlert.scope_id == account_id),
                    and_(BudgetAlert.scope_type == "key", BudgetAlert.scope_id.in_(key_ids)))
            query = query.where(scope)
        if cursor:
            anchor = session.scalar(query.where(BudgetAlert.id == cursor))
            if anchor is None:
                raise ValueError("Invalid alert cursor")
            query = query.where(or_(BudgetAlert.created_at < anchor.created_at,
                                    and_(BudgetAlert.created_at == anchor.created_at,
                                         BudgetAlert.id < anchor.id)))
        rows = list(session.scalars(query.order_by(BudgetAlert.created_at.desc(),
                                                   BudgetAlert.id.desc()).limit(limit + 1)))
        data = []
        for row in rows[:limit]:
            item = {"id": row.id, "code": "budget_exceeded", "scope_type": row.scope_type,
                    "scope_id": row.scope_id, "period_start": _utc_timestamp(row.period_start),
                    "period_end": _utc_timestamp(row.period_end),
                    "created_at": _utc_timestamp(row.created_at)}
            if role != "user" or row.scope_type != "tenant":
                item.update({"policy_revision": row.policy_revision, "currency": row.currency,
                             "limit": row.limit_amount, "spent": row.spent_amount,
                             "held": row.held_amount, "requested": row.requested_amount})
            data.append(item)
        return data, rows[limit - 1].id if len(rows) > limit else None


def set_budget_policy(store, scope_type: str, scope_id: str, mode: str,
                      currency=None, limit_amount=None, period=None, tz_name=None,
                      expected_revision=None, actor=None):
    if scope_type not in ("tenant", "account", "key") or mode not in ("limited", "inherit"):
        raise ValueError("Invalid budget scope or mode")
    if scope_type == "tenant" and mode != "limited":
        raise ValueError("Tenant budget must be explicit")
    if mode == "limited":
        if (not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)
                or not isinstance(limit_amount, str)
                or not re.fullmatch(r"\d+(?:\.\d{1,12})?", limit_amount)
                or period not in ("daily", "monthly") or not isinstance(tz_name, str)):
            raise ValueError("Invalid limited budget")
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Invalid budget timezone")
        if Decimal(limit_amount) > Decimal("1000000000000"):
            raise ValueError("Budget limit too large")
    elif any(value is not None for value in (currency, limit_amount, period, tz_name)):
        raise ValueError("Inherited budget has no independent limit")
    model = {"tenant": Tenant, "account": Account, "key": VirtualKey}[scope_type]
    with Session(store.engine) as session, session.begin():
        subject = session.get(model, scope_id, with_for_update=True)
        if subject is None or subject.status != "active":
            raise BudgetSubjectUnavailable("Active budget subject required")
        if not _allowed(session, scope_type, subject, actor, write=True):
            raise PermissionError("Budget subject outside administrator scope")
        if expected_revision is not None:
            if (isinstance(expected_revision, bool) or not isinstance(expected_revision, int)
                    or expected_revision < 1):
                raise ValueError("Invalid revision")
            if subject.revision != expected_revision:
                raise RevisionConflict("Budget subject revision changed")
        policy = session.scalar(select(BudgetPolicy).where(
            BudgetPolicy.scope_type == scope_type, BudgetPolicy.scope_id == scope_id).with_for_update())
        if policy is None:
            policy = BudgetPolicy(id=new_id("bud"), scope_type=scope_type, scope_id=scope_id,
                                  mode=mode, currency=currency, limit_amount=limit_amount,
                                  period=period, timezone=tz_name)
            session.add(policy)
        else:
            policy.mode = mode
            policy.currency = currency
            policy.limit_amount = limit_amount
            policy.period = period
            policy.timezone = tz_name
            policy.revision += 1
            policy.updated_at = utcnow()
        subject.revision += 1
        session.add(AuditEvent(id=new_id("aud"), subject_id=scope_id, action="budget.policy_set",
                               actor_account_id=actor["account_id"] if actor else None))
        return policy.id


def _window(moment: datetime, period: str, tz_name: str):
    local = moment.astimezone(ZoneInfo(tz_name))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "daily":
        end = start + timedelta(days=1)
    else:
        year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
        end = start.replace(year=year, month=month, day=1)
        start = start.replace(day=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def admit_in_session(session: Session, identity: dict, price_version: str,
                     currency: str, max_output_tokens: int, moment: datetime):
    if (not price_version or not currency or not valid_output_cap(max_output_tokens)
            or moment.tzinfo is None or moment.utcoffset() is None):
        raise BudgetConfigurationError("Price and bounded output tokens required for budget")
    # All admissions in one tenant serialize on PostgreSQL before reading ledger and reservations.
    locked = session.scalar(select(Tenant.id).where(
        Tenant.id == identity["tenant_id"]).with_for_update())
    if locked is None:
        raise BudgetConfigurationError("Tenant unavailable")
    price = session.get(PriceVersion, price_version)
    if price is None or price.currency != currency:
        raise BudgetConfigurationError("Budget price unavailable")
    try:
        reserved_amount = Decimal(price_usage({"input_uncached": 0, "input_cache_read": 0,
                                               "input_cache_write": 0,
                                               "output": max_output_tokens}, price.rates))
    except ValueError:
        raise BudgetConfigurationError("Output price unavailable for budget")
    scopes = (("tenant", identity["tenant_id"], LedgerEntry.tenant_id,
               BudgetReservation.tenant_id),
              ("account", identity["account_id"], LedgerEntry.account_id,
               BudgetReservation.account_id),
              ("key", identity["key_id"], LedgerEntry.key_id,
               BudgetReservation.key_id))
    for scope_type, scope_id, ledger_column, reservation_column in scopes:
        policy = session.scalar(select(BudgetPolicy).where(
            BudgetPolicy.scope_type == scope_type, BudgetPolicy.scope_id == scope_id))
        if scope_type == "tenant":
            if policy is None or policy.mode != "limited":
                raise BudgetConfigurationError("Explicit tenant budget required")
        if policy is None or policy.mode == "inherit":
            continue
        if (policy.mode != "limited" or policy.currency != currency
                or policy.limit_amount is None or policy.period is None or policy.timezone is None):
            raise BudgetConfigurationError("Budget currency or policy unavailable")
        start, end = _window(moment, policy.period, policy.timezone)
        ledger_rows = session.scalars(select(LedgerEntry.billable_delta).where(
            ledger_column == scope_id, LedgerEntry.currency == currency,
            LedgerEntry.created_at >= start, LedgerEntry.created_at < end))
        spent = sum((Decimal(value) for value in ledger_rows), Decimal(0))
        held_rows = session.scalars(select(BudgetReservation.reserved_amount).where(
            reservation_column == scope_id, BudgetReservation.currency == currency,
            BudgetReservation.released_at.is_(None),
            BudgetReservation.created_at >= start, BudgetReservation.created_at < end))
        held = sum((Decimal(value) for value in held_rows), Decimal(0))
        limit = Decimal(policy.limit_amount)
        if spent + held >= limit or spent + held + reserved_amount > limit:
            raise BudgetExceeded(scope_type, scope_id, policy.revision, currency,
                                 policy.limit_amount, format(spent, ".12f"),
                                 format(held, ".12f"), format(reserved_amount, ".12f"),
                                 start, end)
    return format(reserved_amount, ".12f")


def record_budget_alert(store, exceeded: BudgetExceeded) -> bool:
    """Persist one alert per policy revision and local budget period after denial rolls back."""
    try:
        with Session(store.engine) as session, session.begin():
            session.add(BudgetAlert(id=new_id("bal"), scope_type=exceeded.scope_type,
                                    scope_id=exceeded.scope_id,
                                    policy_revision=exceeded.policy_revision,
                                    currency=exceeded.currency,
                                    limit_amount=exceeded.limit_amount,
                                    spent_amount=exceeded.spent_amount,
                                    held_amount=exceeded.held_amount,
                                    requested_amount=exceeded.requested_amount,
                                    period_start=exceeded.period_start,
                                    period_end=exceeded.period_end))
    except IntegrityError:
        with Session(store.engine) as session:
            existing = session.scalar(select(BudgetAlert.id).where(
                BudgetAlert.scope_type == exceeded.scope_type,
                BudgetAlert.scope_id == exceeded.scope_id,
                BudgetAlert.policy_revision == exceeded.policy_revision,
                BudgetAlert.period_start == exceeded.period_start))
        if existing is not None:
            return False
        raise
    logger.warning("Budget admission denied: scope=%s id=%s period=%s",
                   exceeded.scope_type, exceeded.scope_id, exceeded.period_start.isoformat())
    return True


def release_in_session(session: Session, attempt_id: str):
    reservation = session.get(BudgetReservation, attempt_id, with_for_update=True)
    if reservation is not None and reservation.released_at is None:
        reservation.released_at = utcnow()
