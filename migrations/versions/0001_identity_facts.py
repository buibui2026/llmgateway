"""Initial tenant, key authorization, and request fact schema.

Revision ID: 0001_identity_facts
Revises:
"""

from alembic import op

from gateway.store import Base

revision = "0001_identity_facts"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    names = ("tenants", "accounts", "model_aliases", "virtual_keys", "key_grants",
             "request_facts", "attempt_facts", "audit_events")
    Base.metadata.create_all(bind=op.get_bind(), tables=[Base.metadata.tables[name] for name in names])


def downgrade():
    names = ("tenants", "accounts", "model_aliases", "virtual_keys", "key_grants",
             "request_facts", "attempt_facts", "audit_events")
    Base.metadata.drop_all(bind=op.get_bind(), tables=[Base.metadata.tables[name] for name in names])
