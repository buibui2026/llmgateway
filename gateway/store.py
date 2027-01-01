"""Durable identity and request facts for the first service implementation slice."""

import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, Optional

from sqlalchemy import DateTime, ForeignKey, JSON, Integer, String, UniqueConstraint, create_engine, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


def utcnow():
    return datetime.now(timezone.utc)


def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex}"


class Base(DeclarativeBase):
    pass


class BillingConfigurationError(ValueError):
    pass


class BudgetConfigurationError(ValueError):
    pass


class RevisionConflict(ValueError):
    pass


class BudgetSubjectUnavailable(ValueError):
    pass


class BudgetExceeded(ValueError):
    def __init__(self, scope_type, scope_id, policy_revision, currency, limit_amount,
                 spent_amount, held_amount, requested_amount, period_start, period_end):
        super().__init__(f"{scope_type} budget exceeded")
        self.scope_type = scope_type
        self.scope_id = scope_id
        self.policy_revision = policy_revision
        self.currency = currency
        self.limit_amount = limit_amount
        self.spent_amount = spent_amount
        self.held_amount = held_amount
        self.requested_amount = requested_amount
        self.period_start = period_start
        self.period_end = period_end


class IdempotencyConflict(ValueError):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class AdminCredential(Base):
    __tablename__ = "admin_credentials"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    username: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="user")
    password_salt: Mapped[str] = mapped_column(String(32), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AdminSession(Base):
    __tablename__ = "admin_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ModelAlias(Base):
    __tablename__ = "model_aliases"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class ProviderChannel(Base):
    __tablename__ = "provider_channels"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    provider_type: Mapped[str] = mapped_column(String(48), nullable=False)
    chat_url: Mapped[str] = mapped_column(String(500), nullable=False)
    credential_env: Mapped[str] = mapped_column(String(100), nullable=False)
    auth_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="bearer")
    extra_body: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class ModelRoute(Base):
    __tablename__ = "model_routes"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    alias_id: Mapped[str] = mapped_column(ForeignKey("model_aliases.id"), nullable=False, unique=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("provider_channels.id"), nullable=False)
    upstream_model: Mapped[str] = mapped_column(String(100), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="openai_chat")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class VirtualKey(Base):
    __tablename__ = "virtual_keys"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class KeyGrant(Base):
    __tablename__ = "key_grants"
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), primary_key=True)
    alias_id: Mapped[str] = mapped_column(ForeignKey("model_aliases.id"), primary_key=True)


class KeyCreationRequest(Base):
    __tablename__ = "key_creation_requests"
    __table_args__ = (UniqueConstraint("account_id", "idempotency_digest",
                                     name="uq_key_creation_account_idempotency"),)
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    idempotency_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RequestFact(Base):
    __tablename__ = "request_facts"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), nullable=False, index=True)
    model_alias: Mapped[str] = mapped_column(String(100), nullable=False)
    entry_protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="openai_chat")
    upstream_protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="openai_chat")
    route_id: Mapped[Optional[str]] = mapped_column(String(48))
    channel_id: Mapped[Optional[str]] = mapped_column(String(48))
    price_version: Mapped[Optional[str]] = mapped_column(String(100))
    provider_price_version: Mapped[Optional[str]] = mapped_column(String(100))
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    price_schedule_id: Mapped[Optional[str]] = mapped_column(String(48))
    pricing_tier: Mapped[Optional[str]] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="started")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AttemptFact(Base):
    __tablename__ = "attempt_facts"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("request_facts.id"), nullable=False, index=True)
    upstream_model: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="started")
    usage_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    usage: Mapped[Optional[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow,
                                                      nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    actor_account_id: Mapped[Optional[str]] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PriceVersion(Base):
    __tablename__ = "price_versions"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rates: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PriceSchedule(Base):
    __tablename__ = "price_schedules"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    model_alias: Mapped[str] = mapped_column(ForeignKey("model_aliases.id"), nullable=False, index=True)
    upstream_model: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(48), nullable=False)
    pricing_tier: Mapped[str] = mapped_column(String(48), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    price_version: Mapped[str] = mapped_column(ForeignKey("price_versions.id"), nullable=False)
    provider_price_version: Mapped[str] = mapped_column(ForeignKey("price_versions.id"), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class UsageEvent(Base):
    __tablename__ = "usage_events"
    event_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("request_facts.id"), nullable=False, index=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempt_facts.id"), nullable=False, unique=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    price_version: Mapped[str] = mapped_column(ForeignKey("price_versions.id"), nullable=False)
    provider_price_version: Mapped[str] = mapped_column(ForeignKey("price_versions.id"), nullable=False)
    usage_status: Mapped[str] = mapped_column(String(16), nullable=False)
    usage: Mapped[dict] = mapped_column(JSON, nullable=False)
    billable_amount: Mapped[Optional[str]] = mapped_column(String(64))
    provider_cost: Mapped[Optional[str]] = mapped_column(String(64))
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (UniqueConstraint("event_id", "revision", name="uq_ledger_event_revision"),)
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("usage_events.event_id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    billable_delta: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_cost_delta: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BudgetPolicy(Base):
    __tablename__ = "budget_policies"
    __table_args__ = (UniqueConstraint("scope_type", "scope_id", name="uq_budget_policy_scope"),)
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(48), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    limit_amount: Mapped[Optional[str]] = mapped_column(String(64))
    period: Mapped[Optional[str]] = mapped_column(String(16))
    timezone: Mapped[Optional[str]] = mapped_column(String(100))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BudgetReservation(Base):
    __tablename__ = "budget_reservations"
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempt_facts.id"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    key_id: Mapped[str] = mapped_column(ForeignKey("virtual_keys.id"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reserved_amount: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class BudgetAlert(Base):
    __tablename__ = "budget_alerts"
    __table_args__ = (UniqueConstraint("scope_type", "scope_id", "policy_revision", "period_start",
                                      name="uq_budget_alert_period"),)
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    policy_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    limit_amount: Mapped[str] = mapped_column(String(64), nullable=False)
    spent_amount: Mapped[str] = mapped_column(String(64), nullable=False)
    held_amount: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_amount: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Store:
    def __init__(self, database_url: str, key_pepper: str):
        if not key_pepper or len(key_pepper) < 32:
            raise ValueError("GATEWAY_KEY_PEPPER must contain at least 32 characters")
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.pepper = key_pepper.encode()

    def create_schema_for_tests(self):
        Base.metadata.create_all(self.engine)

    def _digest(self, plaintext: str) -> str:
        return hmac.new(self.pepper, plaintext.encode(), hashlib.sha256).hexdigest()

    def create_admin_user(self, account_id: str, username: str, password: str,
                          role: str = "user") -> None:
        if (not username or len(username) > 200 or len(password) < 12
                or role not in ("user", "tenant_admin", "platform_admin")):
            raise ValueError("Username and password of at least 12 characters required")
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()
        with Session(self.engine) as session, session.begin():
            account = session.get(Account, account_id)
            if account is None or account.status != "active":
                raise ValueError("Active account required")
            tenant = session.get(Tenant, account.tenant_id)
            if tenant is None or tenant.status != "active":
                raise ValueError("Active tenant required")
            session.add(AdminCredential(account_id=account_id, username=username, role=role,
                                        password_salt=salt.hex(), password_hash=digest))
            session.add(AuditEvent(id=new_id("aud"), subject_id=account_id, action="admin.user_created"))

    def login_admin(self, username: str, password: str):
        if not username or not password:
            return None
        with Session(self.engine) as session, session.begin():
            row = session.execute(select(AdminCredential, Account, Tenant).join(
                Account, AdminCredential.account_id == Account.id).join(
                Tenant, Account.tenant_id == Tenant.id).where(
                AdminCredential.username == username)).first()
            if row is None:
                return None
            credential, account, tenant = row
            expected = bytes.fromhex(credential.password_hash)
            actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(credential.password_salt),
                                    n=2**14, r=8, p=1)
            if (not hmac.compare_digest(expected, actual) or account.status != "active"
                    or tenant.status != "active"):
                return None
            token = secrets.token_urlsafe(32)
            session.add(AdminSession(id=hashlib.sha256(token.encode()).hexdigest(),
                                     account_id=account.id, expires_at=utcnow() + timedelta(hours=8)))
            session.add(AuditEvent(id=new_id("aud"), subject_id=account.id, action="admin.login"))
            return {"token": token, "tenant_id": tenant.id, "account_id": account.id,
                    "role": credential.role, "csrf_token": self.csrf_token(token)}

    def csrf_token(self, token: str) -> str:
        return hmac.new(self.pepper, ("admin-csrf:" + token).encode(), hashlib.sha256).hexdigest()

    def resolve_admin_session(self, token: str):
        if not token:
            return None
        with Session(self.engine) as session:
            row = session.execute(select(AdminSession, AdminCredential, Account, Tenant).join(
                AdminCredential, AdminSession.account_id == AdminCredential.account_id).join(
                Account, AdminSession.account_id == Account.id).join(
                Tenant, Account.tenant_id == Tenant.id).where(
                AdminSession.id == hashlib.sha256(token.encode()).hexdigest())).first()
            if row is None:
                return None
            saved, credential, account, tenant = row
            expiry = saved.expires_at
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= utcnow() or account.status != "active" or tenant.status != "active":
                return None
            return {"tenant_id": tenant.id, "account_id": account.id,
                    "role": credential.role, "csrf_token": self.csrf_token(token)}

    def logout_admin(self, token: str) -> None:
        with Session(self.engine) as session, session.begin():
            saved = session.get(AdminSession, hashlib.sha256(token.encode()).hexdigest())
            if saved is not None:
                session.delete(saved)

    def create_tenant(self, name: str) -> str:
        tenant_id = new_id("ten")
        with Session(self.engine) as session, session.begin():
            session.add(Tenant(id=tenant_id, name=name))
            session.add(AuditEvent(id=new_id("aud"), subject_id=tenant_id, action="tenant.created"))
        return tenant_id

    def create_account(self, tenant_id: str, name: str) -> str:
        account_id = new_id("acc")
        with Session(self.engine) as session, session.begin():
            tenant = session.get(Tenant, tenant_id)
            if tenant is None or tenant.status != "active":
                raise ValueError("Active tenant required")
            session.add(Account(id=account_id, tenant_id=tenant_id, name=name))
            session.add(AuditEvent(id=new_id("aud"), subject_id=account_id, action="account.created"))
        return account_id

    def create_alias(self, alias: str) -> None:
        if not alias or len(alias) > 100:
            raise ValueError("Invalid alias")
        with Session(self.engine) as session, session.begin():
            existing = session.get(ModelAlias, alias)
            if existing is None:
                session.add(ModelAlias(id=alias))
            elif existing.status != "active":
                raise ValueError("Active alias required")

    def create_channel(self, provider_type: str, chat_url: str, credential_env: str,
                       extra_body: Optional[dict] = None, auth_mode: str = "bearer") -> str:
        from urllib.parse import urlsplit
        parsed = urlsplit(chat_url)
        extra_body = extra_body if extra_body is not None else {}
        if (not provider_type or len(provider_type) > 48 or len(chat_url) > 500
                or parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", credential_env)
                or auth_mode not in ("bearer", "x-api-key")
                or not isinstance(extra_body, dict)
                or set(extra_body) & {"model", "messages", "tools", "stream"}):
            raise ValueError("Invalid channel configuration")
        channel_id = new_id("chn")
        with Session(self.engine) as session, session.begin():
            session.add(ProviderChannel(id=channel_id, provider_type=provider_type,
                                        chat_url=chat_url, credential_env=credential_env,
                                        extra_body=extra_body, auth_mode=auth_mode))
        return channel_id

    def create_route(self, alias: str, channel_id: str, upstream_model: str,
                     protocol: str = "openai_chat") -> str:
        if (not upstream_model or len(upstream_model) > 100 or
                protocol not in ("openai_chat", "anthropic_messages", "openai_responses")):
            raise ValueError("Invalid route configuration")
        route_id = new_id("rte")
        with Session(self.engine) as session, session.begin():
            model_alias = session.get(ModelAlias, alias)
            channel = session.get(ProviderChannel, channel_id)
            if (model_alias is None or model_alias.status != "active" or channel is None
                    or channel.status != "active"):
                raise ValueError("Active alias and channel required")
            session.add(ModelRoute(id=route_id, alias_id=alias, channel_id=channel_id,
                                   upstream_model=upstream_model, protocol=protocol))
        return route_id

    def resolve_route(self, alias: str, protocol: Optional[str] = "openai_chat") -> Optional[dict]:
        with Session(self.engine) as session:
            conditions = [ModelRoute.alias_id == alias, ModelRoute.status == "active",
                          ProviderChannel.status == "active", ModelAlias.status == "active"]
            if protocol is not None:
                conditions.append(ModelRoute.protocol == protocol)
            row = session.execute(select(ModelRoute, ProviderChannel).join(
                ProviderChannel, ModelRoute.channel_id == ProviderChannel.id).join(
                ModelAlias, ModelRoute.alias_id == ModelAlias.id).where(*conditions)).first()
            if row is None:
                return None
            route, channel = row
            return {"route_id": route.id, "channel_id": channel.id,
                    "provider_type": channel.provider_type, "url": channel.chat_url,
                    "auth_mode": channel.auth_mode, "protocol": route.protocol,
                    "credential_env": channel.credential_env, "extra_body": channel.extra_body,
                    "upstream_model": route.upstream_model}

    def publish_price_schedule(self, model_alias: str, upstream_model: str,
                               provider_type: str, pricing_tier: str, currency: str,
                               starts_at: datetime, ends_at: datetime,
                               price_version: str, provider_price_version: str,
                               source_ref: str) -> str:
        if (not model_alias or len(model_alias) > 100 or not upstream_model
                or len(upstream_model) > 100 or not provider_type or len(provider_type) > 48
                or not pricing_tier or len(pricing_tier) > 48 or not source_ref
                or len(source_ref) > 500 or len(currency) != 3 or not currency.isalpha()
                or not currency.isupper() or starts_at.tzinfo is None
                or starts_at.utcoffset() is None or ends_at.tzinfo is None
                or ends_at.utcoffset() is None or starts_at >= ends_at):
            raise ValueError("Invalid price schedule")
        starts_at = starts_at.astimezone(timezone.utc)
        ends_at = ends_at.astimezone(timezone.utc)
        with Session(self.engine) as session, session.begin():
            alias = session.get(ModelAlias, model_alias, with_for_update=True)
            customer = session.get(PriceVersion, price_version)
            provider = session.get(PriceVersion, provider_price_version)
            if (alias is None or alias.status != "active" or customer is None or
                    provider is None or customer.currency != currency or provider.currency != currency):
                raise BillingConfigurationError("Price schedule references unavailable")
            overlap = session.scalar(select(PriceSchedule).where(
                PriceSchedule.model_alias == model_alias,
                PriceSchedule.upstream_model == upstream_model,
                PriceSchedule.starts_at < ends_at,
                PriceSchedule.ends_at > starts_at))
            if overlap is not None:
                saved_start = (overlap.starts_at.replace(tzinfo=timezone.utc)
                               if overlap.starts_at.tzinfo is None
                               else overlap.starts_at.astimezone(timezone.utc))
                saved_end = (overlap.ends_at.replace(tzinfo=timezone.utc)
                             if overlap.ends_at.tzinfo is None
                             else overlap.ends_at.astimezone(timezone.utc))
                if ((saved_start, saved_end, overlap.provider_type, overlap.pricing_tier,
                     overlap.currency, overlap.price_version, overlap.provider_price_version,
                     overlap.source_ref) ==
                        (starts_at, ends_at, provider_type, pricing_tier, currency,
                         price_version, provider_price_version, source_ref)):
                    return overlap.id
                raise BillingConfigurationError("Overlapping price schedule")
            schedule_id = new_id("sch")
            session.add(PriceSchedule(id=schedule_id, model_alias=model_alias,
                                      upstream_model=upstream_model, provider_type=provider_type,
                                      pricing_tier=pricing_tier, currency=currency,
                                      starts_at=starts_at, ends_at=ends_at,
                                      price_version=price_version,
                                      provider_price_version=provider_price_version,
                                      source_ref=source_ref))
        return schedule_id

    def _insert_key(self, session: Session, account_id: str, name: str,
                    aliases: Iterable[str], expires_at: Optional[datetime]):
        plaintext = "gw_" + secrets.token_urlsafe(32)
        key_id = new_id("key")
        session.add(VirtualKey(id=key_id, account_id=account_id, name=name,
                               prefix=plaintext[:12], digest=self._digest(plaintext),
                               expires_at=expires_at))
        session.flush()
        for alias in aliases:
            session.add(KeyGrant(key_id=key_id, alias_id=alias))
        session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.created"))
        return {"id": key_id, "prefix": plaintext[:12], "key": plaintext}

    def create_key(self, account_id: str, name: str, aliases: Iterable[str],
                   expires_at: Optional[datetime] = None) -> Dict[str, str]:
        aliases = set(aliases)
        if not aliases:
            raise ValueError("At least one model alias required")
        with Session(self.engine) as session, session.begin():
            account = session.get(Account, account_id)
            if account is None or account.status != "active":
                raise ValueError("Active account required")
            tenant = session.get(Tenant, account.tenant_id)
            if tenant.status != "active":
                raise ValueError("Active tenant required")
            available = set(session.scalars(select(ModelAlias.id).where(
                ModelAlias.id.in_(aliases), ModelAlias.status == "active")))
            if available != aliases:
                raise ValueError("Unknown or disabled model alias")
            return self._insert_key(session, account_id, name, aliases, expires_at)

    def grant_key_alias(self, key_id: str, alias: str) -> bool:
        """Trusted operator action; account self-service cannot expand its own grants."""
        with Session(self.engine) as session, session.begin():
            key = session.get(VirtualKey, key_id, with_for_update=True)
            model_alias = session.get(ModelAlias, alias)
            if (key is None or key.status != "active" or model_alias is None
                    or model_alias.status != "active"):
                raise ValueError("Active Key and alias required")
            if session.get(KeyGrant, (key_id, alias)) is not None:
                return False
            session.add(KeyGrant(key_id=key_id, alias_id=alias))
            key.revision += 1
            session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.model_granted"))
            return True

    def create_account_key(self, account_id: str, name: str, aliases: Iterable[str],
                           idempotency_key: str):
        aliases = set(aliases)
        if not name or len(name) > 200 or not aliases or any(
                not isinstance(alias, str) or not alias for alias in aliases):
            raise ValueError("Key name and model aliases required")
        if not 16 <= len(idempotency_key) <= 200:
            raise ValueError("Idempotency-Key must be 16 to 200 characters")
        payload_hash = hashlib.sha256(json.dumps({"name": name, "aliases": sorted(aliases)},
                                                 sort_keys=True).encode()).hexdigest()
        dedupe_digest = self._digest("key-create:" + idempotency_key)
        for retry in range(2):
            try:
                with Session(self.engine) as session, session.begin():
                    existing = session.scalar(select(KeyCreationRequest).where(
                        KeyCreationRequest.account_id == account_id,
                        KeyCreationRequest.idempotency_digest == dedupe_digest).with_for_update())
                    if existing is not None:
                        if existing.payload_hash != payload_hash:
                            raise IdempotencyConflict("Idempotency-Key used with different request")
                        key = session.get(VirtualKey, existing.key_id)
                        return {"id": key.id, "name": key.name, "prefix": key.prefix,
                                "status": key.status, "allowed_models": sorted(aliases),
                                "replayed": True}
                    account = session.get(Account, account_id)
                    if account is None or account.status != "active":
                        raise ValueError("Active account required")
                    tenant = session.get(Tenant, account.tenant_id)
                    if tenant is None or tenant.status != "active":
                        raise ValueError("Active tenant required")
                    allowed = set(session.scalars(select(KeyGrant.alias_id).join(
                        VirtualKey, KeyGrant.key_id == VirtualKey.id).join(
                        ModelAlias, KeyGrant.alias_id == ModelAlias.id).where(
                        VirtualKey.account_id == account_id, VirtualKey.status == "active",
                        or_(VirtualKey.expires_at.is_(None), VirtualKey.expires_at > utcnow()),
                        ModelAlias.status == "active")))
                    if not aliases <= allowed:
                        raise PermissionError("Model alias outside account authorization")
                    created = self._insert_key(session, account_id, name, aliases, None)
                    session.add(KeyCreationRequest(id=new_id("idem"), account_id=account_id,
                                                   idempotency_digest=dedupe_digest,
                                                   payload_hash=payload_hash,
                                                   key_id=created["id"]))
                    return {**created, "name": name, "status": "active",
                            "allowed_models": sorted(aliases), "replayed": False}
            except IntegrityError:
                if retry:
                    raise
        raise RuntimeError("Key creation could not be resolved")

    def list_account_keys(self, account_id: str):
        with Session(self.engine) as session:
            keys = list(session.scalars(select(VirtualKey).where(
                VirtualKey.account_id == account_id).order_by(VirtualKey.created_at, VirtualKey.id)))
            return [{"id": key.id, "name": key.name, "prefix": key.prefix,
                     "status": key.status, "allowed_models": sorted(session.scalars(select(
                         KeyGrant.alias_id).where(KeyGrant.key_id == key.id)))} for key in keys]

    def resolve_key(self, plaintext: str, alias: Optional[str] = None) -> Optional[Dict[str, str]]:
        if not plaintext.startswith("gw_"):
            return None
        with Session(self.engine) as session:
            row = session.execute(select(VirtualKey, Account, Tenant).join(
                Account, VirtualKey.account_id == Account.id).join(
                Tenant, Account.tenant_id == Tenant.id).where(
                VirtualKey.digest == self._digest(plaintext))).first()
            if row is None:
                return None
            key, account, tenant = row
            expiry = key.expires_at
            if expiry is not None and expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if (key.status != "active" or account.status != "active" or tenant.status != "active"
                    or (expiry is not None and expiry <= utcnow())):
                return None
            if alias is not None and not session.scalar(select(KeyGrant.key_id).join(
                    ModelAlias, KeyGrant.alias_id == ModelAlias.id).where(
                    KeyGrant.key_id == key.id, KeyGrant.alias_id == alias,
                    ModelAlias.status == "active")):
                return None
            return {"tenant_id": tenant.id, "account_id": account.id, "key_id": key.id}

    def allowed_models(self, plaintext: str):
        identity = self.resolve_key(plaintext)
        if identity is None:
            return None
        with Session(self.engine) as session:
            return list(session.scalars(select(ModelAlias.id).join(
                KeyGrant, KeyGrant.alias_id == ModelAlias.id).where(
                KeyGrant.key_id == identity["key_id"], ModelAlias.status == "active").order_by(ModelAlias.id)))

    def revoke_key(self, key_id: str) -> None:
        with Session(self.engine) as session, session.begin():
            key = session.get(VirtualKey, key_id)
            if key is None:
                raise ValueError("Key not found")
            key.status = "revoked"
            key.revision += 1
            session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.revoked"))

    def rotate_key(self, key_id: str) -> Dict[str, str]:
        with Session(self.engine) as session, session.begin():
            key = session.get(VirtualKey, key_id)
            if key is None or key.status != "active":
                raise ValueError("Active key required")
            aliases = list(session.scalars(select(KeyGrant.alias_id).where(KeyGrant.key_id == key_id)))
            key.status = "revoked"
            key.revision += 1
            session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.rotated"))
            return self._insert_key(session, key.account_id, key.name, aliases, key.expires_at)

    def start_attempt(self, *args, **kwargs):
        try:
            return self._start_attempt_impl(*args, **kwargs)
        except BudgetExceeded as exc:
            from gateway.budget import record_budget_alert
            record_budget_alert(self, exc)
            raise

    def _start_attempt_impl(self, identity: Dict[str, str], alias: str, upstream_model: str,
                      price_version: Optional[str] = None,
                      provider_price_version: Optional[str] = None,
                      currency: Optional[str] = None, scheduled: bool = False,
                      at_time: Optional[datetime] = None, route_id: Optional[str] = None,
                      provider_type: Optional[str] = None,
                      entry_protocol: str = "openai_chat",
                      upstream_protocol: Optional[str] = None,
                      budget_enabled: bool = False,
                      max_output_tokens: Optional[int] = None):
        upstream_protocol = upstream_protocol or entry_protocol
        if (entry_protocol, upstream_protocol) not in (
                ("openai_chat", "openai_chat"),
                ("anthropic_messages", "anthropic_messages"),
                ("openai_chat", "anthropic_messages"),
                ("openai_responses", "openai_responses")):
            raise ValueError("Unsupported protocol")
        request_id, attempt_id = new_id("req"), new_id("att")
        billing_fields = (price_version, provider_price_version, currency)
        if any(billing_fields) and not all(billing_fields):
            raise BillingConfigurationError("Complete billing configuration required")
        if scheduled and any(billing_fields):
            raise BillingConfigurationError("Static and scheduled prices cannot be combined")
        with Session(self.engine) as session, session.begin():
            row = session.execute(select(VirtualKey, Account, Tenant).join(
                Account, VirtualKey.account_id == Account.id).join(
                Tenant, Account.tenant_id == Tenant.id).where(
                VirtualKey.id == identity["key_id"]).with_for_update()).first()
            if row is None:
                raise ValueError("Key no longer available")
            key, account, tenant = row
            expiry = key.expires_at
            if expiry is not None and expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            granted = session.scalar(select(KeyGrant.key_id).join(
                ModelAlias, KeyGrant.alias_id == ModelAlias.id).where(
                KeyGrant.key_id == key.id, KeyGrant.alias_id == alias,
                ModelAlias.status == "active"))
            if (key.status != "active" or account.status != "active" or tenant.status != "active"
                    or (expiry is not None and expiry <= utcnow()) or not granted
                    or account.id != identity["account_id"] or tenant.id != identity["tenant_id"]):
                raise ValueError("Key or model no longer available")
            channel_id = None
            if route_id is not None:
                active_route = session.execute(select(ModelRoute, ProviderChannel).join(
                    ProviderChannel, ModelRoute.channel_id == ProviderChannel.id).where(
                    ModelRoute.id == route_id, ModelRoute.alias_id == alias,
                    ModelRoute.upstream_model == upstream_model,
                    ModelRoute.protocol == upstream_protocol, ModelRoute.status == "active",
                    ProviderChannel.status == "active")).first()
                if active_route is None:
                    raise ValueError("Route no longer available")
                channel_id = active_route[1].id
                if provider_type != active_route[1].provider_type:
                    raise ValueError("Channel changed")
            schedule = None
            if scheduled:
                moment = at_time or utcnow()
                if moment.tzinfo is None:
                    raise BillingConfigurationError("Timezone-aware pricing time required")
                conditions = [PriceSchedule.model_alias == alias,
                              PriceSchedule.upstream_model == upstream_model,
                              PriceSchedule.starts_at <= moment,
                              PriceSchedule.ends_at > moment]
                if provider_type:
                    conditions.append(PriceSchedule.provider_type == provider_type)
                schedules = list(session.scalars(select(PriceSchedule).where(*conditions)))
                if len(schedules) != 1:
                    raise BillingConfigurationError("Unique active price schedule required")
                schedule = schedules[0]
                price_version = schedule.price_version
                provider_price_version = schedule.provider_price_version
                currency = schedule.currency
            if price_version:
                customer_price = session.get(PriceVersion, price_version)
                provider_price = session.get(PriceVersion, provider_price_version)
                if (customer_price is None or provider_price is None or
                        customer_price.currency != currency or provider_price.currency != currency):
                    raise BillingConfigurationError("Billing price configuration unavailable")
            reserved_amount = None
            admission_time = at_time or utcnow()
            if budget_enabled:
                from gateway.budget import admit_in_session
                reserved_amount = admit_in_session(
                    session, identity, price_version, currency, max_output_tokens,
                    admission_time)
            session.add(RequestFact(id=request_id, tenant_id=identity["tenant_id"],
                                    account_id=identity["account_id"], key_id=identity["key_id"],
                                    model_alias=alias, entry_protocol=entry_protocol,
                                    upstream_protocol=upstream_protocol,
                                    route_id=route_id, channel_id=channel_id,
                                    price_version=price_version,
                                    provider_price_version=provider_price_version, currency=currency,
                                    price_schedule_id=schedule.id if schedule else None,
                                    pricing_tier=schedule.pricing_tier if schedule else None))
            session.flush()
            session.add(AttemptFact(id=attempt_id, request_id=request_id,
                                    upstream_model=upstream_model))
            if reserved_amount is not None:
                session.flush()
                session.add(BudgetReservation(attempt_id=attempt_id,
                                              tenant_id=identity["tenant_id"],
                                              account_id=identity["account_id"],
                                              key_id=identity["key_id"], currency=currency,
                                              reserved_amount=reserved_amount,
                                              created_at=admission_time))
        return request_id, attempt_id

    def finish_attempt(self, request_id: str, attempt_id: str, status: str,
                       usage: Optional[dict] = None,
                       expected_status: Optional[str] = None,
                       stale_before: Optional[datetime] = None) -> bool:
        with Session(self.engine) as session, session.begin():
            request = session.get(RequestFact, request_id)
            attempt = session.get(AttemptFact, attempt_id, with_for_update=True)
            if request is None or attempt is None or attempt.request_id != request_id:
                raise ValueError("Unknown request or attempt")
            if expected_status is not None and attempt.status != expected_status:
                return False
            if stale_before is not None:
                last_activity = attempt.last_activity_at
                if last_activity.tzinfo is None:
                    last_activity = last_activity.replace(tzinfo=timezone.utc)
                if last_activity > stale_before:
                    return False
            request.status = status
            attempt.status = status
            attempt.usage = usage
            attempt.usage_status = "confirmed" if usage is not None else "pending"
            if request.price_version:
                from gateway.billing import (_apply_in_session, _fingerprint,
                                             normalize_chat_usage, normalize_messages_usage,
                                             normalize_responses_usage, price_usage)
                normalizers = {"openai_chat": normalize_chat_usage,
                               "anthropic_messages": normalize_messages_usage,
                               "openai_responses": normalize_responses_usage}
                normalized = normalizers[request.upstream_protocol](usage)
                if normalized is not None:
                    try:
                        customer_price = session.get(PriceVersion, request.price_version)
                        provider_price = session.get(PriceVersion, request.provider_price_version)
                        price_usage(normalized, customer_price.rates)
                        price_usage(normalized, provider_price.rates)
                    except (AttributeError, ValueError):
                        normalized = None
                attempt.usage_status = "confirmed" if normalized is not None else "pending"
                event_id = f"usage_{attempt_id}"
                prior = session.get(UsageEvent, event_id, with_for_update=True)
                event = {
                    "event_id": event_id, "revision": prior.revision if prior else 1,
                    "request_id": request_id, "attempt_id": attempt_id,
                    "tenant_id": request.tenant_id, "account_id": request.account_id,
                    "key_id": request.key_id, "model_alias": request.model_alias,
                    "upstream_model": attempt.upstream_model, "currency": request.currency,
                    "price_version": request.price_version,
                    "provider_price_version": request.provider_price_version,
                    **({"pricing_tier": request.pricing_tier} if request.pricing_tier else {}),
                    "usage_status": "confirmed" if normalized is not None else "pending",
                    "usage": normalized if normalized is not None else {
                        "input_uncached": None, "input_cache_read": None,
                        "input_cache_write": None, "output": None},
                }
                fingerprint = _fingerprint(event)
                if prior is not None and fingerprint != prior.payload_hash:
                    event["revision"] = prior.revision + 1
                    fingerprint = _fingerprint(event)
                _apply_in_session(session, event, fingerprint)
            from gateway.budget import release_in_session
            release_in_session(session, attempt_id)
        return True

    def heartbeat_attempt(self, attempt_id: str) -> bool:
        with Session(self.engine) as session, session.begin():
            attempt = session.get(AttemptFact, attempt_id, with_for_update=True)
            if attempt is None or attempt.status != "started":
                return False
            attempt.last_activity_at = utcnow()
        return True

    def recover_abandoned_attempts(self, older_than_seconds: int = 300, limit: int = 100):
        """Close stale started attempts without sending another upstream request."""
        if older_than_seconds < 0 or not 1 <= limit <= 1000:
            raise ValueError("Invalid recovery interval or limit")
        cutoff = utcnow() - timedelta(seconds=older_than_seconds)
        with Session(self.engine) as session:
            rows = list(session.execute(select(AttemptFact.request_id, AttemptFact.id).where(
                AttemptFact.status == "started", AttemptFact.last_activity_at <= cutoff).order_by(
                AttemptFact.last_activity_at, AttemptFact.id).limit(limit)))
        recovered = []
        for request_id, attempt_id in rows:
            if self.finish_attempt(request_id, attempt_id, "incomplete", None,
                                   expected_status="started", stale_before=cutoff):
                recovered.append(attempt_id)
        return recovered

    def list_requests(self, tenant_id: str, account_id: Optional[str] = None):
        with Session(self.engine) as session:
            query = select(RequestFact).where(RequestFact.tenant_id == tenant_id)
            if account_id is not None:
                query = query.where(RequestFact.account_id == account_id)
            return [{"request_id": row.id, "tenant_id": row.tenant_id,
                     "account_id": row.account_id, "key_id": row.key_id,
                     "model_alias": row.model_alias, "status": row.status}
                    for row in session.scalars(query.order_by(RequestFact.created_at, RequestFact.id))]

    def get_account_request(self, tenant_id: str, account_id: str, request_id: str):
        with Session(self.engine) as session:
            request = session.scalar(select(RequestFact).where(
                RequestFact.id == request_id, RequestFact.tenant_id == tenant_id,
                RequestFact.account_id == account_id))
            if request is None:
                return None
            attempts = []
            for attempt in session.scalars(select(AttemptFact).where(
                    AttemptFact.request_id == request_id).order_by(AttemptFact.created_at, AttemptFact.id)):
                event = session.scalar(select(UsageEvent).where(UsageEvent.attempt_id == attempt.id))
                attempts.append({"attempt_id": attempt.id, "status": attempt.status,
                                 "usage_status": event.usage_status if event else attempt.usage_status,
                                 "usage": event.usage if event else None,
                                 "billable_amount": event.billable_amount if event else None,
                                 "currency": event.currency if event else request.currency,
                                 "price_version": event.price_version if event else request.price_version})
            return {"request_id": request.id, "key_id": request.key_id,
                    "model_alias": request.model_alias, "status": request.status,
                    "price_schedule_id": request.price_schedule_id,
                    "pricing_tier": request.pricing_tier,
                    "created_at": (request.created_at if request.created_at.tzinfo is not None
                                   else request.created_at.replace(tzinfo=timezone.utc)).isoformat(),
                    "attempts": attempts}

    def list_account_request_ids(self, tenant_id: str, account_id: str, limit: int,
                                 cursor: Optional[str] = None, key_id: Optional[str] = None):
        with Session(self.engine) as session:
            conditions = [RequestFact.tenant_id == tenant_id,
                          RequestFact.account_id == account_id]
            if key_id:
                conditions.append(RequestFact.key_id == key_id)
            query = select(RequestFact.id).where(*conditions)
            if cursor:
                boundary = session.scalar(select(RequestFact).where(
                    RequestFact.id == cursor, *conditions))
                if boundary is None:
                    raise ValueError("Invalid request cursor")
                query = query.where(tuple_(RequestFact.created_at, RequestFact.id) <
                                    tuple_(boundary.created_at, boundary.id))
            ids = list(session.scalars(query.order_by(
                RequestFact.created_at.desc(), RequestFact.id.desc()).limit(limit + 1)))
            return ids[:limit], ids[limit - 1] if len(ids) > limit else None
