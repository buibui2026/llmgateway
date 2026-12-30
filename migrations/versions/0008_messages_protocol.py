"""Channel auth mode and request entry protocol for native Messages.

Revision ID: 0008_messages_protocol
Revises: 0007_channels_routes
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_messages_protocol"
down_revision = "0007_channels_routes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("provider_channels", sa.Column(
        "auth_mode", sa.String(16), nullable=False, server_default="bearer"))
    op.add_column("request_facts", sa.Column(
        "entry_protocol", sa.String(32), nullable=False, server_default="openai_chat"))
    op.add_column("request_facts", sa.Column(
        "upstream_protocol", sa.String(32), nullable=False, server_default="openai_chat"))


def downgrade():
    op.drop_column("request_facts", "upstream_protocol")
    op.drop_column("request_facts", "entry_protocol")
    op.drop_column("provider_channels", "auth_mode")
