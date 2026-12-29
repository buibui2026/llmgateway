"""Versioned prices, usage snapshots, and append-only ledger entries.

Revision ID: 0002_billing
Revises: 0001_identity_facts
"""

from alembic import op

from gateway.store import Base

revision = "0002_billing"
down_revision = "0001_identity_facts"
branch_labels = None
depends_on = None


def upgrade():
    names = ("price_versions", "usage_events", "ledger_entries")
    Base.metadata.create_all(bind=op.get_bind(), tables=[Base.metadata.tables[name] for name in names])


def downgrade():
    names = ("ledger_entries", "usage_events", "price_versions")
    Base.metadata.drop_all(bind=op.get_bind(), tables=[Base.metadata.tables[name] for name in names])
