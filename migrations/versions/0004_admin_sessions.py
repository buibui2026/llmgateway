"""Account login credentials and durable management sessions.

Revision ID: 0004_admin_sessions
Revises: 0003_request_price_snapshot
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_admin_sessions"
down_revision = "0003_request_price_snapshot"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("admin_credentials",
                    sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), primary_key=True),
                    sa.Column("username", sa.String(200), nullable=False, unique=True),
                    sa.Column("role", sa.String(24), nullable=False),
                    sa.Column("password_salt", sa.String(32), nullable=False),
                    sa.Column("password_hash", sa.String(128), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("admin_sessions",
                    sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), nullable=False),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_admin_sessions_account_id", "admin_sessions", ["account_id"])


def downgrade():
    op.drop_index("ix_admin_sessions_account_id", "admin_sessions")
    op.drop_table("admin_sessions")
    op.drop_table("admin_credentials")
