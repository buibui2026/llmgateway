"""Resource revisions and actor-aware budget administration.

Revision ID: 0011_budget_management
Revises: 0010_budget_alerts_recovery
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_budget_management"
down_revision = "0010_budget_alerts_recovery"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("tenants", "accounts", "virtual_keys"):
        op.add_column(table, sa.Column("revision", sa.Integer(), nullable=False,
                                       server_default="1"))
    op.add_column("audit_events", sa.Column("actor_account_id", sa.String(48)))


def downgrade():
    op.drop_column("audit_events", "actor_account_id")
    for table in ("virtual_keys", "accounts", "tenants"):
        op.drop_column(table, "revision")
