"""One active OpenAI Chat route per alias, with channel credential references.

Revision ID: 0007_channels_routes
Revises: 0006_price_schedules
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_channels_routes"
down_revision = "0006_price_schedules"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("provider_channels",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("provider_type", sa.String(48), nullable=False),
                    sa.Column("chat_url", sa.String(500), nullable=False),
                    sa.Column("credential_env", sa.String(100), nullable=False),
                    sa.Column("extra_body", sa.JSON(), nullable=False),
                    sa.Column("status", sa.String(16), nullable=False))
    op.create_table("model_routes",
                    sa.Column("id", sa.String(48), primary_key=True),
                    sa.Column("alias_id", sa.String(100), sa.ForeignKey("model_aliases.id"),
                              nullable=False, unique=True),
                    sa.Column("channel_id", sa.String(48), sa.ForeignKey("provider_channels.id"),
                              nullable=False),
                    sa.Column("upstream_model", sa.String(100), nullable=False),
                    sa.Column("protocol", sa.String(32), nullable=False),
                    sa.Column("status", sa.String(16), nullable=False))
    op.add_column("request_facts", sa.Column("route_id", sa.String(48)))
    op.add_column("request_facts", sa.Column("channel_id", sa.String(48)))


def downgrade():
    op.drop_column("request_facts", "channel_id")
    op.drop_column("request_facts", "route_id")
    op.drop_table("model_routes")
    op.drop_table("provider_channels")
