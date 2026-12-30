"""Create one immutable local price version from an operator-owned JSON file."""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import create_price_version
from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", required=True)
    parser.add_argument("--currency", required=True)
    parser.add_argument("--rates-file", type=Path, required=True)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    rates = json.loads(args.rates_file.read_text())
    create_price_version(Store(database_url, pepper), args.id, args.currency, rates)
    print(f"Created price version {args.id} ({args.currency}).")


if __name__ == "__main__":
    main()
