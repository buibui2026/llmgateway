"""Read a local account billing summary as a trusted gateway operator."""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import billing_summary
from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--currency", required=True)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    summary = billing_summary(Store(database_url, pepper), args.tenant_id,
                              args.account_id, args.currency)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
