"""Read recent durable budget threshold alerts as a trusted database operator."""

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import BudgetAlert, Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope-id", help="Optional tenant, account or Key ID")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    store = Store(database_url, pepper)
    with Session(store.engine) as session:
        query = select(BudgetAlert).order_by(BudgetAlert.created_at.desc(), BudgetAlert.id).limit(args.limit)
        if args.scope_id:
            query = query.where(BudgetAlert.scope_id == args.scope_id)
        rows = list(session.scalars(query))
        for row in rows:
            print(json.dumps({"id": row.id, "scope_type": row.scope_type,
                              "scope_id": row.scope_id, "policy_revision": row.policy_revision,
                              "currency": row.currency, "limit": row.limit_amount,
                              "spent": row.spent_amount, "held": row.held_amount,
                              "requested": row.requested_amount,
                              "period_start": row.period_start.isoformat(),
                              "period_end": row.period_end.isoformat(),
                              "created_at": row.created_at.isoformat()},
                             ensure_ascii=False))
    store.engine.dispose()


if __name__ == "__main__":
    main()
