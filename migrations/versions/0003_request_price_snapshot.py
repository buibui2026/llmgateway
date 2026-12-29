"""Freeze account and provider price versions at request start.

Revision ID: 0003_request_price_snapshot
Revises: 0002_billing
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_request_price_snapshot"
down_revision = "0002_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("request_facts", sa.Column("price_version", sa.String(100), nullable=True))
    op.add_column("request_facts", sa.Column("provider_price_version", sa.String(100), nullable=True))
    op.add_column("request_facts", sa.Column("currency", sa.String(3), nullable=True))


def downgrade():
    op.drop_column("request_facts", "currency")
    op.drop_column("request_facts", "provider_price_version")
    op.drop_column("request_facts", "price_version")
