"""One-time local bootstrap for the database-backed gateway slice."""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--alias", default="coding-main")
    parser.add_argument("--provider", default="deepseek")
    parser.add_argument("--chat-url", default="https://api.deepseek.com/chat/completions")
    parser.add_argument("--upstream-model", default="deepseek-flash")
    parser.add_argument("--credential-env", default="DEEPSEEK_API_KEY")
    parser.add_argument("--extra-body-json", default='{"thinking":{"type":"disabled"}}')
    parser.add_argument("--output", type=Path, default=Path(".env.db"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output file already exists; refusing to replace a virtual key")
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    store = Store(database_url, pepper)
    try:
        extra_body = json.loads(args.extra_body_json)
    except ValueError:
        parser.error("--extra-body-json must be valid JSON")
    store.create_alias(args.alias)
    channel_id = store.create_channel(args.provider, args.chat_url, args.credential_env, extra_body)
    store.create_route(args.alias, channel_id, args.upstream_model)
    tenant_id = store.create_tenant(args.tenant)
    account_id = store.create_account(tenant_id, args.account)
    key = store.create_key(account_id, "initial", [args.alias])
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(f"GATEWAY_VIRTUAL_KEY={key['key']}\n")
    args.output.chmod(0o600)
    print(f"Created tenant {tenant_id}, account {account_id}, key {key['id']}.")
    print(f"Virtual key written only to {args.output}; keep this file local.")


if __name__ == "__main__":
    main()
