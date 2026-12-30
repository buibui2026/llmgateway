"""Budget policy and in-flight request reservations.

Revision ID: 0009_budget_admission
Revises: 0008_messages_protocol
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_budget_admission"
down_revision = "0008_messages_protocol"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("budget_policies",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("scope_type", sa.String(16), nullable=False),
                    sa.Column("scope_id", sa.String(48), nullable=False),
                    sa.Column("mode", sa.String(16), nullable=False),
                    sa.Column("currency", sa.String(3)),
                    sa.Column("limit_amount", sa.String(64)),
                    sa.Column("period", sa.String(16)),
                    sa.Column("timezone", sa.String(100)),
                    sa.Column("revision", sa.Integer(), nullable=False),
                    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
                    sa.UniqueConstraint("scope_type", "scope_id", name="uq_budget_policy_scope"))
    op.create_table("budget_reservations",
                    sa.Column("attempt_id", sa.String(48), sa.ForeignKey("attempt_facts.id"),
                              primary_key=True),
                    sa.Column("tenant_id", sa.String(48), sa.ForeignKey("tenants.id"), nullable=False),
                    sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), nullable=False),
                    sa.Column("key_id", sa.String(48), sa.ForeignKey("virtual_keys.id"), nullable=False),
                    sa.Column("currency", sa.String(3), nullable=False),
                    sa.Column("reserved_amount", sa.String(64), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("released_at", sa.DateTime(timezone=True)))
    for name in ("tenant_id", "account_id", "key_id"):
        op.create_index(f"ix_budget_reservations_{name}", "budget_reservations", [name])


def downgrade():
    for name in ("key_id", "account_id", "tenant_id"):
        op.drop_index(f"ix_budget_reservations_{name}", "budget_reservations")
    op.drop_table("budget_reservations")
    op.drop_table("budget_policies")
