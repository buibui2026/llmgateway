"""Publish DeepSeek peak/offpeak windows from a reviewed local holiday file."""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.providers.deepseek_pricing import price_windows
from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--calendar-file", type=Path, required=True)
    parser.add_argument("--start-date", required=True, help="UTC date, inclusive")
    parser.add_argument("--end-date", required=True, help="UTC date, exclusive")
    parser.add_argument("--model-alias", required=True)
    parser.add_argument("--upstream-model", default="deepseek-flash")
    parser.add_argument("--currency", default="CNY")
    parser.add_argument("--account-offpeak", required=True)
    parser.add_argument("--provider-offpeak", required=True)
    parser.add_argument("--account-peak", required=True)
    parser.add_argument("--provider-peak", required=True)
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    calendar = json.loads(args.calendar_file.read_text())
    required = {"coverage_start", "coverage_end", "holidays", "source_ref"}
    if not isinstance(calendar, dict) or not required <= set(calendar):
        parser.error("Calendar requires coverage_start, coverage_end, holidays and source_ref")
    if not isinstance(calendar["holidays"], list) or not calendar["source_ref"]:
        parser.error("Calendar holidays and source_ref are required")
    windows = price_windows(date.fromisoformat(args.start_date), date.fromisoformat(args.end_date),
                            {date.fromisoformat(value) for value in calendar["holidays"]},
                            date.fromisoformat(calendar["coverage_start"]),
                            date.fromisoformat(calendar["coverage_end"]))
    versions = {"offpeak": (args.account_offpeak, args.provider_offpeak),
                "peak": (args.account_peak, args.provider_peak)}
    store = Store(database_url, pepper)
    for window in windows:
        account_version, provider_version = versions[window.pricing_tier]
        store.publish_price_schedule(args.model_alias, args.upstream_model, "deepseek",
                                     window.pricing_tier, args.currency, window.starts_at,
                                     window.ends_at, account_version, provider_version,
                                     calendar["source_ref"])
    print(f"Published or verified {len(windows)} DeepSeek price windows.")


if __name__ == "__main__":
    main()
