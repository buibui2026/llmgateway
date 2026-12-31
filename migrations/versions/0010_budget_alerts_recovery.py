"""Budget denial alerts and heartbeat-based stale-attempt recovery.

Revision ID: 0010_budget_alerts_recovery
Revises: 0009_budget_admission
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_budget_alerts_recovery"
down_revision = "0009_budget_admission"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("attempt_facts", sa.Column("last_activity_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE attempt_facts SET last_activity_at = created_at")
    op.alter_column("attempt_facts", "last_activity_at", nullable=False)
    op.create_table("budget_alerts",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("scope_type", sa.String(16), nullable=False),
                    sa.Column("scope_id", sa.String(48), nullable=False),
                    sa.Column("policy_revision", sa.Integer(), nullable=False),
                    sa.Column("currency", sa.String(3), nullable=False),
                    sa.Column("limit_amount", sa.String(64), nullable=False),
                    sa.Column("spent_amount", sa.String(64), nullable=False),
                    sa.Column("held_amount", sa.String(64), nullable=False),
                    sa.Column("requested_amount", sa.String(64), nullable=False),
                    sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.UniqueConstraint("scope_type", "scope_id", "policy_revision", "period_start",
                                        name="uq_budget_alert_period"))
    op.create_index("ix_budget_alerts_scope_id", "budget_alerts", ["scope_id"])


def downgrade():
    op.drop_index("ix_budget_alerts_scope_id", "budget_alerts")
    op.drop_table("budget_alerts")
    op.drop_column("attempt_facts", "last_activity_at")
