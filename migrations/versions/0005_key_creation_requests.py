"""Durable idempotency for account Key creation.

Revision ID: 0005_key_creation_requests
Revises: 0004_admin_sessions
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_key_creation_requests"
down_revision = "0004_admin_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("key_creation_requests",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), nullable=False),
                    sa.Column("idempotency_digest", sa.String(64), nullable=False),
                    sa.Column("payload_hash", sa.String(64), nullable=False),
                    sa.Column("key_id", sa.String(48), sa.ForeignKey("virtual_keys.id"), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.UniqueConstraint("account_id", "idempotency_digest",
                                        name="uq_key_creation_account_idempotency"))
    op.create_index("ix_key_creation_requests_account_id", "key_creation_requests", ["account_id"])


def downgrade():
    op.drop_index("ix_key_creation_requests_account_id", "key_creation_requests")
    op.drop_table("key_creation_requests")
