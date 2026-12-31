"""Disposable real DeepSeek Chat billing smoke check; incurs one provider call."""

import argparse
import asyncio
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import create_price_version
from gateway.budget import set_budget_policy
from gateway.store import AttemptFact, Store, UsageEvent


def read_credential(path):
    for line in path.read_text().splitlines():
        match = re.fullmatch(r"\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.*?)\s*", line)
        if match:
            return match.group(1).strip().strip('"\'')
    return ""


async def call_gateway(password, prompt):
    from gateway.app import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://gateway", timeout=120) as client:
        login = await client.post("/admin/v1/session", json={
            "username": "smoke-user", "password": password})
        if login.status_code != 200:
            raise SystemExit("Management login failed")
        issued = await client.post("/admin/v1/keys", json={
            "name": "smoke-issued", "allowed_models": ["coding-main"]}, headers={
            "X-CSRF-Token": login.json()["csrf_token"],
            "Idempotency-Key": secrets.token_urlsafe(24)})
        if issued.status_code != 201:
            raise SystemExit("Management Key creation failed")
        response = await client.post("/v1/chat/completions",
                                     headers={"Authorization": f"Bearer {issued.json()['key']}"},
                                     json={"model": "coding-main", "messages": [
                                         {"role": "user", "content": prompt}], "max_tokens": 16})
        summary = await client.get("/admin/v1/usage/summary?currency=CNY")
        return response, summary, issued.json()["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    credentials = parser.add_mutually_exclusive_group(required=True)
    credentials.add_argument("--credential-file", type=Path)
    credentials.add_argument("--credential-stdin", action="store_true",
                             help="Read one credential line from standard input; keep it out of files")
    parser.add_argument("--prompt", help="Short disposable prompt; required with --credential-stdin")
    args = parser.parse_args()
    if args.credential_stdin:
        if args.prompt is None:
            parser.error("--prompt is required with --credential-stdin")
        credential = (getpass.getpass("DeepSeek credential: ") if sys.stdin.isatty()
                      else sys.stdin.readline().strip())
    else:
        if not args.credential_file.is_file():
            parser.error("Credential file does not exist")
        credential = read_credential(args.credential_file)
    if not credential:
        parser.error("DeepSeek credential is missing")
    if args.prompt is None and sys.stdin.isatty():
        parser.error("Provide a short prompt on standard input")
    prompt = (args.prompt if args.prompt is not None else sys.stdin.read()).strip()
    if not prompt or len(prompt) > 500:
        parser.error("Prompt must contain 1 to 500 characters")
    with tempfile.TemporaryDirectory() as directory:
        database_url = f"sqlite:///{Path(directory) / 'smoke.db'}"
        os.environ.update({
            "GATEWAY_DATABASE_URL": database_url,
            "GATEWAY_KEY_PEPPER": secrets.token_urlsafe(48),
            "GATEWAY_BILLING_PRICE_VERSION": "smoke_account",
            "GATEWAY_PROVIDER_PRICE_VERSION": "smoke_provider",
            "GATEWAY_BILLING_CURRENCY": "CNY",
            "GATEWAY_BUDGET_MODE": "1",
            "GATEWAY_ADMIN_COOKIE_SECURE": "0",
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
        channel_id = store.create_channel(
            "deepseek", "https://api.deepseek.com/chat/completions",
            "DEEPSEEK_API_KEY", {"thinking": {"type": "disabled"}})
        store.create_route("coding-main", channel_id, "deepseek-flash")
        tenant = store.create_tenant("smoke")
        set_budget_policy(store, "tenant", tenant, "limited", "CNY", "0.01",
                          "daily", "Asia/Shanghai")
        account = store.create_account(tenant, "smoke")
        store.create_key(account, "bootstrap", ["coding-main"])
        password = secrets.token_urlsafe(32)
        store.create_admin_user(account, "smoke-user", password)
        response, summary, issued_key_id = asyncio.run(call_gateway(password, prompt))
        with Session(store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers.get("x-request-id")).one_or_none()
            event = session.get(UsageEvent, f"usage_{attempt.id}") if attempt else None
            result = {"http_status": response.status_code,
                      "attempt_status": attempt.status if attempt else None,
                      "usage_status": attempt.usage_status if attempt else None,
                      "event_persisted": event is not None,
                      "ledger_confirmed": bool(event and event.billable_amount is not None),
                      "account_summary_matches": bool(
                          event and event.key_id == issued_key_id and summary.status_code == 200 and
                          summary.json()["confirmed_amount"] == event.billable_amount)}
        print(json.dumps(result, sort_keys=True))
        if result != {"http_status": 200, "attempt_status": "completed",
                       "usage_status": "confirmed", "event_persisted": True,
                       "ledger_confirmed": True, "account_summary_matches": True}:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
