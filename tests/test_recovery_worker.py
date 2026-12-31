"""A database-backed app lifespan reclaims abandoned attempts without manual CLI use."""

import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from gateway.app import app, get_store, lifespan
from gateway.store import AttemptFact, Store, utcnow


class RecoveryMigrationTests(unittest.TestCase):
    def test_existing_attempt_gets_heartbeat_on_upgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            database_url = f"sqlite:///{Path(directory) / 'upgrade.db'}"
            env = {**os.environ, "GATEWAY_DATABASE_URL": database_url}
            root = Path(__file__).resolve().parents[1]
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "0009_budget_admission"],
                           env=env, cwd=root, check=True, capture_output=True)
            store = Store(database_url, "p" * 32)
            # Seed through the 0009 schema: the current ORM contains columns added in 0011.
            with Session(store.engine) as session, session.begin():
                session.execute(text("INSERT INTO tenants (id, name, status) "
                                     "VALUES ('ten_upgrade', 'upgrade', 'active')"))
                session.execute(text("INSERT INTO accounts (id, tenant_id, name, status) "
                                     "VALUES ('acc_upgrade', 'ten_upgrade', 'dev', 'active')"))
                session.execute(text("INSERT INTO model_aliases (id, status) "
                                     "VALUES ('coding-main', 'active')"))
                session.execute(text("INSERT INTO virtual_keys "
                                     "(id, account_id, name, prefix, digest, status, created_at) "
                                     "VALUES ('key_upgrade', 'acc_upgrade', 'upgrade', 'gw_', "
                                     "'legacy-digest', 'active', :created_at)"),
                                {"created_at": utcnow()})
                session.execute(text("INSERT INTO request_facts "
                                     "(id, tenant_id, account_id, key_id, model_alias, status, created_at) "
                                     "VALUES ('req_upgrade', 'ten_upgrade', 'acc_upgrade', "
                                     "'key_upgrade', 'coding-main', 'started', :created_at)"),
                                {"created_at": utcnow()})
                session.execute(text("INSERT INTO audit_events "
                                     "(id, subject_id, action, created_at) "
                                     "VALUES ('aud_upgrade', 'ten_upgrade', 'tenant.created', :created_at)"),
                                {"created_at": utcnow()})
                session.execute(text("INSERT INTO attempt_facts "
                                     "(id, request_id, upstream_model, status, usage_status, created_at) "
                                     "VALUES (:id, :request_id, :model, :status, :usage_status, :created_at)"),
                                {"id": "att_upgrade", "request_id": "req_upgrade", "model": "mock-model",
                                 "status": "started", "usage_status": "pending", "created_at": utcnow()})
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                           env=env, cwd=root, check=True, capture_output=True)
            with Session(store.engine) as session:
                attempt = session.get(AttemptFact, "att_upgrade")
                self.assertEqual(attempt.last_activity_at, attempt.created_at)
                for table, row_id in (("tenants", "ten_upgrade"),
                                      ("accounts", "acc_upgrade"),
                                      ("virtual_keys", "key_upgrade")):
                    self.assertEqual(session.execute(text(
                        f"SELECT revision FROM {table} WHERE id = :id"),
                        {"id": row_id}).scalar_one(), 1)
                self.assertIsNone(session.execute(text(
                    "SELECT actor_account_id FROM audit_events WHERE id = 'aud_upgrade'"
                )).scalar_one())
            store.engine.dispose()


class RecoveryWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_scan_recovers_stale_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            database_url = f"sqlite:///{Path(directory) / 'recovery.db'}"
            store = Store(database_url, "p" * 32)
            store.create_schema_for_tests()
            store.create_alias("coding-main")
            tenant = store.create_tenant("recovery")
            account = store.create_account(tenant, "dev")
            key = store.create_key(account, "laptop", ["coding-main"])
            request_id, attempt_id = store.start_attempt(
                store.resolve_key(key["key"]), "coding-main", "mock-model")
            with Session(store.engine) as session, session.begin():
                attempt = session.get(AttemptFact, attempt_id)
                attempt.created_at = utcnow() - timedelta(minutes=10)
                attempt.last_activity_at = attempt.created_at
            names = ("GATEWAY_DATABASE_URL", "GATEWAY_KEY_PEPPER", "GATEWAY_RECOVERY_MODE")
            previous = {name: os.environ.get(name) for name in names}
            os.environ.update({"GATEWAY_DATABASE_URL": database_url,
                               "GATEWAY_KEY_PEPPER": "p" * 32,
                               "GATEWAY_RECOVERY_MODE": "1"})
            try:
                async with lifespan(app):
                    for _ in range(100):
                        with Session(store.engine) as session:
                            if session.get(AttemptFact, attempt_id).status == "incomplete":
                                break
                        await asyncio.sleep(0.01)
                    else:
                        self.fail("Startup recovery did not close the stale attempt")
                with Session(store.engine) as session:
                    self.assertEqual(session.get(AttemptFact, attempt_id).status, "incomplete")
            finally:
                for name, value in previous.items():
                    if value is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = value
                cached = get_store(database_url, "p" * 32)
                cached.engine.dispose()
                get_store.cache_clear()
                store.engine.dispose()


if __name__ == "__main__":
    unittest.main()
