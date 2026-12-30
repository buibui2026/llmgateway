"""Set one budget policy as a trusted database operator."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.budget import set_budget_policy
from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope-type", choices=("tenant", "account", "key"), required=True)
    parser.add_argument("--scope-id", required=True)
    parser.add_argument("--mode", choices=("limited", "inherit"), required=True)
    parser.add_argument("--currency")
    parser.add_argument("--limit", dest="limit_amount")
    parser.add_argument("--period", choices=("daily", "monthly"))
    parser.add_argument("--timezone", dest="tz_name")
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    try:
        policy_id = set_budget_policy(Store(database_url, pepper), args.scope_type,
                                      args.scope_id, args.mode, args.currency,
                                      args.limit_amount, args.period, args.tz_name)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Updated {args.scope_type} budget policy {policy_id}.")


if __name__ == "__main__":
    main()
