"""Publish one verified price window in the local database."""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-alias", required=True)
    parser.add_argument("--upstream-model", required=True)
    parser.add_argument("--provider-type", required=True)
    parser.add_argument("--pricing-tier", required=True)
    parser.add_argument("--currency", required=True)
    parser.add_argument("--starts-at", required=True, help="RFC3339 with timezone")
    parser.add_argument("--ends-at", required=True, help="RFC3339 with timezone")
    parser.add_argument("--price-version", required=True)
    parser.add_argument("--provider-price-version", required=True)
    parser.add_argument("--source-ref", required=True)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    starts_at = datetime.fromisoformat(args.starts_at.replace("Z", "+00:00"))
    ends_at = datetime.fromisoformat(args.ends_at.replace("Z", "+00:00"))
    schedule_id = Store(database_url, pepper).publish_price_schedule(
        args.model_alias, args.upstream_model, args.provider_type,
        args.pricing_tier, args.currency, starts_at, ends_at,
        args.price_version, args.provider_price_version, args.source_ref)
    print(f"Published price schedule {schedule_id}.")


if __name__ == "__main__":
    main()
