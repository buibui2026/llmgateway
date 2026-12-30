"""Close stale local attempts as pending; never repeats a provider call."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-than-seconds", type=int, default=300)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    recovered = Store(database_url, pepper).recover_abandoned_attempts(
        args.older_than_seconds, args.limit)
    print(f"Recovered {len(recovered)} stale attempts as incomplete/pending.")


if __name__ == "__main__":
    main()
