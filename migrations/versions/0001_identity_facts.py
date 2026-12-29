"""Initial tenant, key authorization, and request fact schema.

Revision ID: 0001_identity_facts
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_identity_facts"
down_revision = None
branch_labels = None
depends_on = None


def initial_metadata():
    """Freeze this historical schema independently of later ORM changes."""
    metadata = sa.MetaData()
    sa.Table("tenants", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("name", sa.String(200), nullable=False),
             sa.Column("status", sa.String(16), nullable=False))
    sa.Table("accounts", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("tenant_id", sa.String(48), sa.ForeignKey("tenants.id"), nullable=False, index=True),
             sa.Column("name", sa.String(200), nullable=False),
             sa.Column("status", sa.String(16), nullable=False))
    sa.Table("model_aliases", metadata,
             sa.Column("id", sa.String(100), primary_key=True),
             sa.Column("status", sa.String(16), nullable=False))
    sa.Table("virtual_keys", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), nullable=False, index=True),
             sa.Column("name", sa.String(200), nullable=False),
             sa.Column("prefix", sa.String(20), nullable=False),
             sa.Column("digest", sa.String(64), nullable=False, unique=True),
             sa.Column("status", sa.String(16), nullable=False),
             sa.Column("expires_at", sa.DateTime(timezone=True)),
             sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    sa.Table("key_grants", metadata,
             sa.Column("key_id", sa.String(48), sa.ForeignKey("virtual_keys.id"), primary_key=True),
             sa.Column("alias_id", sa.String(100), sa.ForeignKey("model_aliases.id"), primary_key=True))
    sa.Table("request_facts", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("tenant_id", sa.String(48), sa.ForeignKey("tenants.id"), nullable=False, index=True),
             sa.Column("account_id", sa.String(48), sa.ForeignKey("accounts.id"), nullable=False, index=True),
             sa.Column("key_id", sa.String(48), sa.ForeignKey("virtual_keys.id"), nullable=False, index=True),
             sa.Column("model_alias", sa.String(100), nullable=False),
             sa.Column("status", sa.String(24), nullable=False),
             sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    sa.Table("attempt_facts", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("request_id", sa.String(48), sa.ForeignKey("request_facts.id"), nullable=False, index=True),
             sa.Column("upstream_model", sa.String(100), nullable=False),
             sa.Column("status", sa.String(24), nullable=False),
             sa.Column("usage_status", sa.String(16), nullable=False),
             sa.Column("usage", sa.JSON()),
             sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    sa.Table("audit_events", metadata,
             sa.Column("id", sa.String(48), primary_key=True),
             sa.Column("subject_id", sa.String(48), nullable=False, index=True),
             sa.Column("action", sa.String(48), nullable=False),
             sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    return metadata


def upgrade():
    initial_metadata().create_all(bind=op.get_bind())


def downgrade():
    initial_metadata().drop_all(bind=op.get_bind())
