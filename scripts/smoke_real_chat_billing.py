"""Disposable real DeepSeek Chat billing smoke check; incurs one provider call."""

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import create_price_version
from gateway.store import AttemptFact, Store, UsageEvent


def read_credential(path):
    for line in path.read_text().splitlines():
        match = re.fullmatch(r"\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.*?)\s*", line)
        if match:
            return match.group(1).strip().strip('"\'')
    return ""


async def call_gateway(key, prompt):
    from gateway.app import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://gateway", timeout=120) as client:
        return await client.post("/v1/chat/completions",
                                 headers={"Authorization": f"Bearer {key}"},
                                 json={"model": "coding-main", "messages": [
                                     {"role": "user", "content": prompt}], "max_tokens": 16})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credential-file", type=Path, required=True)
    args = parser.parse_args()
    if not args.credential_file.is_file():
        parser.error("Credential file does not exist")
    credential = read_credential(args.credential_file)
    if not credential:
        parser.error("Credential file has no DEEPSEEK_API_KEY")
    if sys.stdin.isatty():
        parser.error("Provide a short prompt on standard input")
    prompt = sys.stdin.read().strip()
    if not prompt or len(prompt) > 500:
        parser.error("Prompt must contain 1 to 500 characters")
    with tempfile.TemporaryDirectory() as directory:
        database_url = f"sqlite:///{Path(directory) / 'smoke.db'}"
        os.environ.update({
            "GATEWAY_DATABASE_URL": database_url,
            "GATEWAY_KEY_PEPPER": "local-smoke-pepper-only-0000000000000000",
            "GATEWAY_BILLING_PRICE_VERSION": "smoke_account",
            "GATEWAY_PROVIDER_PRICE_VERSION": "smoke_provider",
            "GATEWAY_BILLING_CURRENCY": "CNY",
            "GATEWAY_UPSTREAM_URL": "https://api.deepseek.com/chat/completions",
            "GATEWAY_UPSTREAM_MODEL": "deepseek-flash",
            "GATEWAY_UPSTREAM_EXTRA_BODY": '{"thinking":{"type":"disabled"}}',
            "DEEPSEEK_API_KEY": credential,
        })
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True)
        store = Store(database_url, os.environ["GATEWAY_KEY_PEPPER"])
        rates = {"input_uncached": "2.000000000000", "input_cache_read": "1.000000000000",
                 "output": "8.000000000000"}
        create_price_version(store, "smoke_account", "CNY", rates)
        create_price_version(store, "smoke_provider", "CNY", rates)
        store.create_alias("coding-main")
        tenant = store.create_tenant("smoke")
        account = store.create_account(tenant, "smoke")
        key = store.create_key(account, "smoke", ["coding-main"])
        response = asyncio.run(call_gateway(key["key"], prompt))
        with Session(store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers.get("x-request-id")).one_or_none()
            event = session.get(UsageEvent, f"usage_{attempt.id}") if attempt else None
            result = {"http_status": response.status_code,
                      "attempt_status": attempt.status if attempt else None,
                      "usage_status": attempt.usage_status if attempt else None,
                      "event_persisted": event is not None,
                      "ledger_confirmed": bool(event and event.billable_amount is not None)}
        print(json.dumps(result, sort_keys=True))
        if result != {"http_status": 200, "attempt_status": "completed",
                       "usage_status": "confirmed", "event_persisted": True,
                       "ledger_confirmed": True}:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
