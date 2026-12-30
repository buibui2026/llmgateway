"""Operator-only grant of an existing model alias to an existing virtual Key."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--alias", required=True)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    changed = Store(database_url, pepper).grant_key_alias(args.key_id, args.alias)
    print("Grant added." if changed else "Grant already exists.")


if __name__ == "__main__":
    main()
