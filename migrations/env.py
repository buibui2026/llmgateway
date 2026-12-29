"""Alembic environment; DATABASE_URL is supplied by the deployment."""

import os

from alembic import context
from sqlalchemy import create_engine

from gateway.store import Base

target_metadata = Base.metadata


def run_migrations_offline():
    url = os.environ["GATEWAY_DATABASE_URL"]
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = create_engine(os.environ["GATEWAY_DATABASE_URL"], pool_pre_ping=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
