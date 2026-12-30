"""Published time windows and request price provenance.

Revision ID: 0006_price_schedules
Revises: 0005_key_creation_requests
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_price_schedules"
down_revision = "0005_key_creation_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("request_facts", sa.Column("price_schedule_id", sa.String(48)))
    op.add_column("request_facts", sa.Column("pricing_tier", sa.String(48)))
    op.create_table("price_schedules",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("model_alias", sa.String(100), sa.ForeignKey("model_aliases.id"), nullable=False),
                    sa.Column("upstream_model", sa.String(100), nullable=False),
                    sa.Column("provider_type", sa.String(48), nullable=False),
                    sa.Column("pricing_tier", sa.String(48), nullable=False),
                    sa.Column("currency", sa.String(3), nullable=False),
                    sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("price_version", sa.String(100), sa.ForeignKey("price_versions.id"), nullable=False),
                    sa.Column("provider_price_version", sa.String(100), sa.ForeignKey("price_versions.id"), nullable=False),
                    sa.Column("source_ref", sa.String(500), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_price_schedules_model_alias", "price_schedules", ["model_alias"])


def downgrade():
    op.drop_index("ix_price_schedules_model_alias", "price_schedules")
    op.drop_table("price_schedules")
    op.drop_column("request_facts", "pricing_tier")
    op.drop_column("request_facts", "price_schedule_id")
