"""Create a local account login from a password file without printing the password."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--role", choices=("user", "tenant_admin", "platform_admin"),
                        default="user")
    args = parser.parse_args()
    if not args.password_file.is_file():
        parser.error("Password file does not exist")
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    pepper = os.getenv("GATEWAY_KEY_PEPPER")
    if not database_url or not pepper:
        parser.error("GATEWAY_DATABASE_URL and GATEWAY_KEY_PEPPER are required")
    password = args.password_file.read_text().rstrip("\r\n")
    Store(database_url, pepper).create_admin_user(args.account_id, args.username, password,
                                                   role=args.role)
    print(f"Created {args.role} login for {args.account_id}.")


if __name__ == "__main__":
    main()
