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
from gateway.store import AttemptFact, RequestFact, Store, utcnow


class RecoveryMigrationTests(unittest.TestCase):
    def test_existing_attempt_gets_heartbeat_on_upgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            database_url = f"sqlite:///{Path(directory) / 'upgrade.db'}"
            env = {**os.environ, "GATEWAY_DATABASE_URL": database_url}
            root = Path(__file__).resolve().parents[1]
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "0009_budget_admission"],
                           env=env, cwd=root, check=True, capture_output=True)
            store = Store(database_url, "p" * 32)
            store.create_alias("coding-main")
            tenant = store.create_tenant("upgrade")
            account = store.create_account(tenant, "dev")
            key = store.create_key(account, "upgrade", ["coding-main"])
            with Session(store.engine) as session, session.begin():
                session.add(RequestFact(id="req_upgrade", tenant_id=tenant, account_id=account,
                                        key_id=key["id"], model_alias="coding-main"))
                session.flush()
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
