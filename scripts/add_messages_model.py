"""Register one Anthropic Messages endpoint for a database-backed model alias."""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alias", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--messages-url", required=True)
    parser.add_argument("--upstream-model", required=True)
    parser.add_argument("--credential-env", required=True,
                        help="Environment variable name, never the credential value")
    parser.add_argument("--auth-mode", choices=("x-api-key", "bearer"), default="x-api-key")
    parser.add_argument("--extra-body-json", default="{}")
    args = parser.parse_args()
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    try:
        extra_body = json.loads(args.extra_body_json)
    except ValueError:
        parser.error("--extra-body-json must be valid JSON")
    store = Store(database_url, pepper)
    store.create_alias(args.alias)
    channel_id = store.create_channel(args.provider, args.messages_url, args.credential_env,
                                      extra_body, args.auth_mode)
    route_id = store.create_route(args.alias, channel_id, args.upstream_model,
                                  protocol="anthropic_messages")
    print(f"Registered Messages alias {args.alias}, channel {channel_id}, route {route_id}.")
    print("Grant the alias to a Key and publish its price before calling it.")


if __name__ == "__main__":
    main()
