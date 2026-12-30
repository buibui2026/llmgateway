"""Durable identity and request facts for the first service implementation slice."""

import hashlib
import hmac
import json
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


class IdempotencyConflict(ValueError):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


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


class VirtualKey(Base):
    __tablename__ = "virtual_keys"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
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
    price_version: Mapped[Optional[str]] = mapped_column(String(100))
    provider_price_version: Mapped[Optional[str]] = mapped_column(String(100))
    currency: Mapped[Optional[str]] = mapped_column(String(3))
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


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PriceVersion(Base):
    __tablename__ = "price_versions"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rates: Mapped[dict] = mapped_column(JSON, nullable=False)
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

    def create_admin_user(self, account_id: str, username: str, password: str) -> None:
        if not username or len(username) > 200 or len(password) < 12:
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
            session.add(AdminCredential(account_id=account_id, username=username, role="user",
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
        with Session(self.engine) as session, session.begin():
            session.add(ModelAlias(id=alias))

    def _insert_key(self, session: Session, account_id: str, name: str,
                    aliases: Iterable[str], expires_at: Optional[datetime]):
        plaintext = "gw_" + secrets.token_urlsafe(32)
        key_id = new_id("key")
        session.add(VirtualKey(id=key_id, account_id=account_id, name=name,
                               prefix=plaintext[:12], digest=self._digest(plaintext),
                               expires_at=expires_at))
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
                KeyGrant.key_id == identity["key_id"], ModelAlias.status == "active")))

    def revoke_key(self, key_id: str) -> None:
        with Session(self.engine) as session, session.begin():
            key = session.get(VirtualKey, key_id)
            if key is None:
                raise ValueError("Key not found")
            key.status = "revoked"
            session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.revoked"))

    def rotate_key(self, key_id: str) -> Dict[str, str]:
        with Session(self.engine) as session, session.begin():
            key = session.get(VirtualKey, key_id)
            if key is None or key.status != "active":
                raise ValueError("Active key required")
            aliases = list(session.scalars(select(KeyGrant.alias_id).where(KeyGrant.key_id == key_id)))
            key.status = "revoked"
            session.add(AuditEvent(id=new_id("aud"), subject_id=key_id, action="key.rotated"))
            return self._insert_key(session, key.account_id, key.name, aliases, key.expires_at)

    def start_attempt(self, identity: Dict[str, str], alias: str, upstream_model: str,
                      price_version: Optional[str] = None,
                      provider_price_version: Optional[str] = None,
                      currency: Optional[str] = None):
        request_id, attempt_id = new_id("req"), new_id("att")
        billing_fields = (price_version, provider_price_version, currency)
        if any(billing_fields) and not all(billing_fields):
            raise BillingConfigurationError("Complete billing configuration required")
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
            if price_version:
                customer_price = session.get(PriceVersion, price_version)
                provider_price = session.get(PriceVersion, provider_price_version)
                if (customer_price is None or provider_price is None or
                        customer_price.currency != currency or provider_price.currency != currency):
                    raise BillingConfigurationError("Billing price configuration unavailable")
            session.add(RequestFact(id=request_id, tenant_id=identity["tenant_id"],
                                    account_id=identity["account_id"], key_id=identity["key_id"],
                                    model_alias=alias, price_version=price_version,
                                    provider_price_version=provider_price_version, currency=currency))
            session.add(AttemptFact(id=attempt_id, request_id=request_id,
                                    upstream_model=upstream_model))
        return request_id, attempt_id

    def finish_attempt(self, request_id: str, attempt_id: str, status: str,
                       usage: Optional[dict] = None) -> None:
        with Session(self.engine) as session, session.begin():
            request = session.get(RequestFact, request_id)
            attempt = session.get(AttemptFact, attempt_id)
            if request is None or attempt is None or attempt.request_id != request_id:
                raise ValueError("Unknown request or attempt")
            request.status = status
            attempt.status = status
            attempt.usage = usage
            attempt.usage_status = "confirmed" if usage is not None else "pending"
            if request.price_version:
                from gateway.billing import _apply_in_session, _fingerprint, normalize_chat_usage, price_usage
                normalized = normalize_chat_usage(usage)
                if normalized is not None:
                    try:
                        customer_price = session.get(PriceVersion, request.price_version)
                        provider_price = session.get(PriceVersion, request.provider_price_version)
                        price_usage(normalized, customer_price.rates)
                        price_usage(normalized, provider_price.rates)
                    except (AttributeError, ValueError):
                        normalized = None
                attempt.usage_status = "confirmed" if normalized is not None else "pending"
                event = {
                    "event_id": f"usage_{attempt_id}", "revision": 1,
                    "request_id": request_id, "attempt_id": attempt_id,
                    "tenant_id": request.tenant_id, "account_id": request.account_id,
                    "key_id": request.key_id, "model_alias": request.model_alias,
                    "upstream_model": attempt.upstream_model, "currency": request.currency,
                    "price_version": request.price_version,
                    "provider_price_version": request.provider_price_version,
                    "usage_status": "confirmed" if normalized is not None else "pending",
                    "usage": normalized if normalized is not None else {
                        "input_uncached": None, "input_cache_read": None,
                        "input_cache_write": None, "output": None},
                }
                _apply_in_session(session, event, _fingerprint(event))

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
                    "created_at": request.created_at.isoformat(), "attempts": attempts}

    def list_account_request_ids(self, tenant_id: str, account_id: str, limit: int,
                                 cursor: Optional[str] = None):
        with Session(self.engine) as session:
            query = select(RequestFact.id).where(
                RequestFact.tenant_id == tenant_id, RequestFact.account_id == account_id)
            if cursor:
                boundary = session.scalar(select(RequestFact).where(
                    RequestFact.id == cursor, RequestFact.tenant_id == tenant_id,
                    RequestFact.account_id == account_id))
                if boundary is None:
                    raise ValueError("Invalid request cursor")
                query = query.where(tuple_(RequestFact.created_at, RequestFact.id) <
                                    tuple_(boundary.created_at, boundary.id))
            ids = list(session.scalars(query.order_by(
                RequestFact.created_at.desc(), RequestFact.id.desc()).limit(limit + 1)))
            return ids[:limit], ids[limit - 1] if len(ids) > limit else None
