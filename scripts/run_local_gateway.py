"""Run D2 gateway with a local DeepSeek credential file, without copying it."""

import argparse
import os
import re
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--credential-file", type=Path, required=True,
                        help="Local env file containing DEEPSEEK_API_KEY")
    args = parser.parse_args()
    if not os.getenv("GATEWAY_DATABASE_URL") and not os.getenv("GATEWAY_VIRTUAL_KEY"):
        parser.error("GATEWAY_VIRTUAL_KEY is required without GATEWAY_DATABASE_URL")
    if not args.credential_file.is_file():
        parser.error("Credential file does not exist")
    key = None
    for line in args.credential_file.read_text().splitlines():
        match = re.fullmatch(r"\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.*?)\s*", line)
        if match:
            key = match.group(1).strip().strip('"\'')
    if not key:
        parser.error("Credential file has no DEEPSEEK_API_KEY")
    os.environ["DEEPSEEK_API_KEY"] = key
    os.environ.setdefault("GATEWAY_UPSTREAM_EXTRA_BODY", '{"thinking":{"type":"disabled"}}')
    uvicorn.run("gateway.app:app", host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
