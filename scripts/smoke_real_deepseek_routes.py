"""Disposable DeepSeek text, SSE, or tool smoke check with bounded provider calls."""

import argparse
import asyncio
import getpass
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.billing import billing_summary, create_price_version
from gateway.budget import set_budget_policy
from gateway.store import AttemptFact, RequestFact, Store, UsageEvent

RATES = {
    "offpeak": {"input_uncached": "1", "input_cache_read": "0.02", "output": "4"},
    "peak": {"input_uncached": "2", "input_cache_read": "0.04", "output": "8"},
}


def has_stream_terminal(body, path):
    if path == "/v1/chat/completions":
        return "data: [DONE]" in body
    expected = ("message_stop" if path == "/v1/messages" else "response.completed")
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                event = json.loads(line[5:].strip())
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == expected:
                return True
    return False


async def exercise(key, phase):
    from gateway.app import app

    headers = {"Authorization": f"Bearer {key}"}
    prompt = "Reply with OK."
    cases = (
        ("chat_native", "/v1/chat/completions", headers,
         {"model": "live-chat", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 32}),
        ("messages_native", "/v1/messages", {"x-api-key": key},
         {"model": "live-messages", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 32}),
        ("chat_bridge", "/v1/chat/completions", headers,
         {"model": "live-messages", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 32}),
        ("responses_native", "/v1/responses", headers,
         {"model": "live-responses", "input": prompt, "max_output_tokens": 32}),
    )
    results = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://gateway", timeout=120) as client:
        for name, path, request_headers, body in cases:
            if phase == "stream":
                body = {**body, "stream": True}
                if path == "/v1/chat/completions":
                    body["stream_options"] = {"include_usage": True}
            response = await client.post(path, headers=request_headers, json=body)
            complete = phase != "stream" or has_stream_terminal(response.text, path)
            results.append({"route": name, "http_status": response.status_code,
                            "request_id": response.headers.get("x-request-id"),
                            "stream_terminal": complete})
            if response.status_code != 200 or not complete:
                break
    return results


def final_text(style, payload):
    if style == "chat":
        return payload["choices"][0]["message"].get("content") or ""
    if style == "messages":
        return "".join(block.get("text", "") for block in payload.get("content", [])
                       if block.get("type") == "text")
    return "".join(part.get("text", "") for item in payload.get("output", [])
                   if item.get("type") == "message" for part in item.get("content", [])
                   if part.get("type") == "output_text")


async def exercise_tools(key):
    from gateway.app import app

    prompt = "Call lookup_nonce once, then include its returned value in your final answer."
    nonce = "nonce-7429"
    schema = {"type": "object", "properties": {}}
    description = "Return a test nonce. Call this function before replying."
    chat_tool = {"type": "function", "function": {"name": "lookup_nonce",
                 "description": description, "parameters": schema}}
    messages_tool = {"name": "lookup_nonce", "description": description,
                     "input_schema": schema}
    responses_tool = {"type": "function", "name": "lookup_nonce",
                      "description": description, "parameters": schema}
    headers = {"Authorization": f"Bearer {key}"}
    cases = (
        ("chat_native", "chat", "/v1/chat/completions", headers,
         {"model": "live-chat", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 64, "tools": [chat_tool], "tool_choice": {
              "type": "function", "function": {"name": "lookup_nonce"}}}),
        ("messages_native", "messages", "/v1/messages", {"x-api-key": key},
         {"model": "live-messages", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 64, "tools": [messages_tool], "tool_choice": {
              "type": "tool", "name": "lookup_nonce"}}),
        ("chat_bridge", "chat", "/v1/chat/completions", headers,
         {"model": "live-messages", "messages": [{"role": "user", "content": prompt}],
          "max_tokens": 64, "tools": [chat_tool], "tool_choice": {
              "type": "function", "function": {"name": "lookup_nonce"}}}),
        ("responses_native", "responses", "/v1/responses", headers,
         {"model": "live-responses", "input": [{"role": "user", "content": prompt}],
          "max_output_tokens": 64, "tools": [responses_tool], "tool_choice": {
              "type": "function", "name": "lookup_nonce"}}),
    )
    results = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://gateway", timeout=120) as client:
        for name, style, path, request_headers, first_body in cases:
            first = await client.post(path, headers=request_headers, json=first_body)
            first_record = {"route": name + "_tool_call", "http_status": first.status_code,
                            "request_id": first.headers.get("x-request-id")}
            results.append(first_record)
            if first.status_code != 200:
                break
            payload = first.json()
            if style == "chat":
                message = payload["choices"][0]["message"]
                calls = message.get("tool_calls") or []
                if not calls:
                    first_record["tool_call"] = False
                    break
                call = calls[0]
                assistant = {"role": "assistant", "content": message.get("content"),
                             "tool_calls": calls}
                second_body = {**first_body, "messages": [*first_body["messages"], assistant,
                               {"role": "tool", "tool_call_id": call["id"], "content": nonce}],
                               "tool_choice": "none"}
            elif style == "messages":
                calls = [item for item in payload.get("content", [])
                         if item.get("type") == "tool_use"]
                if not calls:
                    first_record["tool_call"] = False
                    break
                call = calls[0]
                second_body = {**first_body, "messages": [*first_body["messages"],
                               {"role": "assistant", "content": payload["content"]},
                               {"role": "user", "content": [{"type": "tool_result",
                                "tool_use_id": call["id"], "content": nonce}]}],
                               "tool_choice": {"type": "none"}}
            else:
                calls = [item for item in payload.get("output", [])
                         if item.get("type") == "function_call"]
                if not calls:
                    first_record["tool_call"] = False
                    break
                call = calls[0]
                second_body = {**first_body, "input": [*first_body["input"], call,
                               {"type": "function_call_output", "call_id": call["call_id"],
                                "output": nonce}], "tool_choice": "none"}
            first_record["tool_call"] = True
            second = await client.post(path, headers=request_headers, json=second_body)
            second_record = {"route": name + "_tool_result", "http_status": second.status_code,
                             "request_id": second.headers.get("x-request-id")}
            if second.status_code == 200:
                second_record["nonce_returned"] = nonce in final_text(style, second.json())
            results.append(second_record)
            if second.status_code != 200 or not second_record.get("nonce_returned"):
                break
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credential-stdin", action="store_true", required=True,
                        help="Read one credential line without saving it to disk")
    parser.add_argument("--tier", choices=RATES, required=True,
                        help="Select the verified DeepSeek CNY price tier for the call time")
    parser.add_argument("--phase", choices=("basic", "stream", "tools"), default="basic")
    args = parser.parse_args()
    credential = (getpass.getpass("DeepSeek credential: ") if sys.stdin.isatty()
                  else sys.stdin.readline().strip())
    if not credential:
        parser.error("DeepSeek credential is missing")
    with tempfile.TemporaryDirectory() as directory:
        database_url = f"sqlite:///{Path(directory) / 'smoke.db'}"
        pepper = secrets.token_urlsafe(48)
        os.environ.update({"GATEWAY_DATABASE_URL": database_url,
                           "GATEWAY_KEY_PEPPER": pepper,
                           "GATEWAY_BILLING_PRICE_VERSION": "live_customer",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "live_provider",
                           "GATEWAY_BILLING_CURRENCY": "CNY",
                           "GATEWAY_PRICE_SCHEDULE_MODE": "0",
                           "GATEWAY_BUDGET_MODE": "1",
                           "DEEPSEEK_API_KEY": credential})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True)
        store = Store(database_url, pepper)
        for version in ("live_customer", "live_provider"):
            create_price_version(store, version, "CNY", RATES[args.tier])
        for alias in ("live-chat", "live-messages", "live-responses"):
            store.create_alias(alias)
        chat_channel = store.create_channel(
            "deepseek", "https://api.deepseek.com/chat/completions", "DEEPSEEK_API_KEY",
            {"thinking": {"type": "disabled"}})
        store.create_route("live-chat", chat_channel, "deepseek-flash")
        messages_channel = store.create_channel(
            "deepseek", "https://api.deepseek.com/anthropic/v1/messages", "DEEPSEEK_API_KEY",
            {"thinking": {"type": "disabled"}}, auth_mode="x-api-key")
        store.create_route("live-messages", messages_channel, "deepseek-flash",
                           protocol="anthropic_messages")
        responses_channel = store.create_channel(
            "deepseek", "https://api.deepseek.com/responses", "DEEPSEEK_API_KEY",
            {"reasoning": {"effort": "none"}})
        store.create_route("live-responses", responses_channel, "deepseek-flash",
                           protocol="openai_responses")
        tenant = store.create_tenant("real-smoke")
        account = store.create_account(tenant, "real-smoke")
        set_budget_policy(store, "tenant", tenant, "limited", "CNY", "0.02",
                          "daily", "Asia/Shanghai")
        key = store.create_key(account, "real-smoke", ["live-chat", "live-messages",
                                                        "live-responses"])
        results = asyncio.run(exercise_tools(key["key"]) if args.phase == "tools" else
                              exercise(key["key"], args.phase))
        with Session(store.engine) as session:
            for result in results:
                request = session.get(RequestFact, result["request_id"])
                attempt = session.query(AttemptFact).filter_by(
                    request_id=result["request_id"]).one_or_none() if request else None
                event = session.get(UsageEvent, f"usage_{attempt.id}") if attempt else None
                result["attempt_status"] = attempt.status if attempt else None
                result["usage_status"] = attempt.usage_status if attempt else None
                result["ledger_confirmed"] = bool(event and event.billable_amount is not None)
        summary = billing_summary(store, tenant, account, "CNY")
        for result in results:
            result.pop("request_id", None)
        report = {"tier": args.tier, "phase": args.phase, "routes": results,
                  "confirmed_amount_cny": summary["confirmed_amount"],
                  "pending_attempt_count": summary["pending_attempt_count"]}
        print(json.dumps(report, sort_keys=True))
        success = (len(results) == (8 if args.phase == "tools" else 4) and all(
            item["http_status"] == 200 and item.get("stream_terminal", True)
            and item["attempt_status"] == "completed"
            and item["usage_status"] == "confirmed" and item["ledger_confirmed"]
            for item in results) and summary["pending_attempt_count"] == 0
            and (args.phase != "tools" or all(
                item.get("tool_call") if item["route"].endswith("_tool_call")
                else item.get("nonce_returned") for item in results)))
        store.engine.dispose()
        if not success:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
