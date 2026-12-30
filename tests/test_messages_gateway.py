"""Native Messages requests use the same Key, route facts, and ledger as Chat."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from gateway.app import app, get_store
from gateway.billing import billing_summary, create_price_version
from gateway.budget import set_budget_policy
from gateway.bridge import chat_to_messages
from gateway.store import AttemptFact, RequestFact, Store, UsageEvent


class FakeMessagesUpstream(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append({"path": self.path, "body": body,
                           "key": self.headers.get("x-api-key"),
                           "version": self.headers.get("anthropic-version")})
        if body.get("stream"):
            first = {"type": "message_start", "message": {
                "id": "msg_synthetic", "type": "message", "role": "assistant",
                "model": body["model"], "content": [], "stop_reason": None,
                "usage": {"input_tokens": 10, "cache_read_input_tokens": 2,
                          "cache_creation_input_tokens": 3, "output_tokens": 1}}}
            frames = [first,
                      {"type": "content_block_start", "index": 0, "content_block": {
                          "type": "tool_use", "id": "tool_synthetic", "name": "read_fixture", "input": {}}},
                      {"type": "content_block_delta", "index": 0, "delta": {
                          "type": "input_json_delta", "partial_json": '{"path":"fixture.txt"}'}},
                      {"type": "content_block_stop", "index": 0},
                      {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                       "usage": {"output_tokens": 5}}]
            if body["messages"][0]["content"] != "incomplete":
                frames.append({"type": "message_stop"})
            data = b"".join((f"event: {item['type']}\ndata: " + json.dumps(item) + "\n\n").encode()
                            for item in frames)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        has_result = any(isinstance(message.get("content"), list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result"
            for block in message["content"]) for message in body["messages"])
        content = ([{"type": "text", "text": "nonce-synthetic"}] if has_result else
                   [{"type": "tool_use", "id": "tool_synthetic", "name": "read_fixture",
                     "input": {"path": "fixture.txt"}}] if body.get("tools") else
                   [{"type": "text", "text": "synthetic answer"}])
        result = {"id": "msg_synthetic", "type": "message", "role": "assistant",
                  "model": body["model"], "content": content,
                  "stop_reason": "tool_use" if content[0]["type"] == "tool_use" else "end_turn",
                  "usage": {"input_tokens": 10, "cache_read_input_tokens": 2,
                            "cache_creation_input_tokens": 3, "output_tokens": 5}}
        if body["messages"][0]["content"] == "missing usage":
            result.pop("usage")
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MessagesGatewayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.database_url = f"sqlite:///{Path(cls.tmp.name) / 'messages.db'}"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeMessagesUpstream)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        names = ("GATEWAY_DATABASE_URL", "GATEWAY_KEY_PEPPER", "MESSAGES_TEST_KEY",
                 "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
                 "GATEWAY_BILLING_CURRENCY", "GATEWAY_PRICE_SCHEDULE_MODE", "GATEWAY_BUDGET_MODE")
        cls.previous = {name: os.environ.get(name) for name in names}
        os.environ.update({"GATEWAY_DATABASE_URL": cls.database_url,
                           "GATEWAY_KEY_PEPPER": "m" * 32,
                           "MESSAGES_TEST_KEY": "test-upstream-messages-key",
                           "GATEWAY_BILLING_PRICE_VERSION": "messages_customer",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "messages_provider",
                           "GATEWAY_BILLING_CURRENCY": "CNY",
                           "GATEWAY_PRICE_SCHEDULE_MODE": "0", "GATEWAY_BUDGET_MODE": "0"})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        cls.store = Store(cls.database_url, "m" * 32)
        rates = {"input_uncached": "2", "input_cache_read": "1",
                 "input_cache_write": "3", "output": "8"}
        create_price_version(cls.store, "messages_customer", "CNY", rates)
        create_price_version(cls.store, "messages_provider", "CNY", rates)
        cls.store.create_alias("coding-messages")
        channel = cls.store.create_channel(
            "mock-messages", f"http://127.0.0.1:{cls.server.server_port}/v1/messages",
            "MESSAGES_TEST_KEY", auth_mode="x-api-key")
        cls.route = cls.store.create_route("coding-messages", channel, "mock-messages-model",
                                           protocol="anthropic_messages")
        cls.tenant = cls.store.create_tenant("messages")
        cls.account = cls.store.create_account(cls.tenant, "dev")
        cls.key = cls.store.create_key(cls.account, "messages", ["coding-messages"])

    @classmethod
    def tearDownClass(cls):
        get_store.cache_clear()
        cls.store.engine.dispose()
        cls.server.shutdown()
        cls.server.server_close()
        for name, value in cls.previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        cls.tmp.cleanup()

    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway")
        FakeMessagesUpstream.calls.clear()

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_budget_blocks_messages_and_chat_bridge_before_upstream(self):
        tenant = self.store.create_tenant("messages-budget")
        account = self.store.create_account(tenant, "dev")
        key = self.store.create_key(account, "budget", ["coding-messages"])
        set_budget_policy(self.store, "tenant", tenant, "limited", "CNY", "0",
                          "daily", "Asia/Shanghai")
        os.environ["GATEWAY_BUDGET_MODE"] = "1"
        try:
            native = await self.client.post("/v1/messages", headers={
                "x-api-key": key["key"]}, json=self.payload())
            bridge = await self.client.post("/v1/chat/completions", headers={
                "Authorization": f"Bearer {key['key']}"}, json={
                "model": "coding-messages", "messages": [{"role": "user", "content": "hello"}],
                "max_tokens": 10})
            self.assertEqual((native.status_code, bridge.status_code), (429, 429))
            self.assertEqual(native.headers["X-Gateway-Error-Code"], "budget_exceeded")
            self.assertEqual(bridge.json()["error"]["code"], "budget_exceeded")
            self.assertEqual(FakeMessagesUpstream.calls, [])
        finally:
            os.environ["GATEWAY_BUDGET_MODE"] = "0"

    def payload(self, content="hello", **extra):
        return {"model": "coding-messages", "messages": [{"role": "user", "content": content}],
                "max_tokens": 128, **extra}

    async def test_text_tool_round_trip_and_ledger(self):
        key = self.store.create_key(self.account, "messages-tool-loop", ["coding-messages"])
        headers = {"x-api-key": key["key"], "anthropic-version": "2023-06-01"}
        listed = await self.client.get("/v1/models", headers={
            "Authorization": f"Bearer {key['key']}"})
        self.assertEqual([item["id"] for item in listed.json()["data"]], ["coding-messages"])
        tools = [{"name": "read_fixture", "input_schema": {"type": "object",
                  "properties": {"path": {"type": "string"}}}}]
        first = await self.client.post("/v1/messages", headers=headers,
                                       json=self.payload(tools=tools))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["model"], "coding-messages")
        call = first.json()["content"][0]
        self.assertEqual((call["type"], call["id"]), ("tool_use", "tool_synthetic"))
        second_body = self.payload(tools=tools)
        second_body["messages"].extend([{"role": "assistant", "content": first.json()["content"]},
                                         {"role": "user", "content": [{"type": "tool_result",
                                          "tool_use_id": call["id"], "content": "nonce-synthetic"}]}])
        second = await self.client.post("/v1/messages", headers=headers, json=second_body)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["content"][0]["text"], "nonce-synthetic")
        self.assertEqual([call["path"] for call in FakeMessagesUpstream.calls],
                         ["/v1/messages", "/v1/messages"])
        self.assertEqual(FakeMessagesUpstream.calls[0]["key"], "test-upstream-messages-key")
        self.assertEqual(FakeMessagesUpstream.calls[1]["body"]["messages"][-1]["content"][0][
            "tool_use_id"], "tool_synthetic")
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, first.headers["x-request-id"])
            attempt = session.query(AttemptFact).filter_by(request_id=request.id).one()
            event = session.get(UsageEvent, f"usage_{attempt.id}")
            self.assertEqual((request.entry_protocol, request.route_id),
                             ("anthropic_messages", self.route))
            self.assertEqual(event.usage, {"input_uncached": 10, "input_cache_read": 2,
                                            "input_cache_write": 3, "output": 5})
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "by_key"][key["id"]], "0.000142000000")

    async def test_stream_keeps_tool_events_and_final_usage(self):
        response = await self.client.post("/v1/messages", headers={"x-api-key": self.key["key"]},
                                          json=self.payload(stream=True))
        self.assertEqual(response.status_code, 200)
        self.assertIn('"model":"coding-messages"', response.text)
        self.assertIn("tool_synthetic", response.text)
        self.assertIn("event: message_stop", response.text)
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, response.headers["x-request-id"])
            attempt = session.query(AttemptFact).filter_by(request_id=request.id).one()
            self.assertEqual((attempt.status, attempt.usage_status), ("completed", "confirmed"))
            self.assertEqual(attempt.usage["output_tokens"], 5)

    async def test_incomplete_stream_and_missing_usage_are_pending(self):
        headers = {"Authorization": f"Bearer {self.key['key']}"}
        incomplete = await self.client.post("/v1/messages", headers=headers,
                                            json=self.payload("incomplete", stream=True))
        missing = await self.client.post("/v1/messages", headers=headers,
                                         json=self.payload("missing usage"))
        self.assertEqual((incomplete.status_code, missing.status_code), (200, 200))
        with Session(self.store.engine) as session:
            attempts = [session.query(AttemptFact).filter_by(request_id=response.headers[
                "x-request-id"]).one() for response in (incomplete, missing)]
            self.assertEqual([(a.status, a.usage_status) for a in attempts],
                             [("incomplete", "pending"), ("completed", "pending")])

    async def test_auth_conflict_and_invalid_request_have_no_upstream_call(self):
        bad = await self.client.post("/v1/messages", headers={"x-api-key": self.key["key"],
                                     "Authorization": f"Bearer {self.key['key']}"},
                                     json=self.payload())
        self.assertEqual(bad.status_code, 400)
        missing = await self.client.post("/v1/messages", json=self.payload())
        self.assertEqual(missing.status_code, 401)
        wrong = await self.client.post("/v1/messages", headers={"x-api-key": self.key["key"]},
                                       json=self.payload(max_tokens=0))
        self.assertEqual(wrong.status_code, 400)
        self.assertFalse(FakeMessagesUpstream.calls)

    async def test_chat_bridge_tool_round_trip_and_shared_ledger(self):
        key = self.store.create_key(self.account, "bridge-tool-loop", ["coding-messages"])
        headers = {"Authorization": f"Bearer {key['key']}"}
        tool = {"type": "function", "function": {"name": "read_fixture",
                "parameters": {"type": "object", "properties": {
                    "path": {"type": "string"}}}}}
        body = {"model": "coding-messages", "max_completion_tokens": 128,
                "messages": [{"role": "system", "content": "Use the named fixture."},
                             {"role": "user", "content": "Read fixture.txt"}],
                "tools": [tool], "tool_choice": "auto"}
        first = await self.client.post("/v1/chat/completions", headers=headers, json=body)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["model"], "coding-messages")
        self.assertEqual(first.json()["choices"][0]["finish_reason"], "tool_calls")
        call = first.json()["choices"][0]["message"]["tool_calls"][0]
        self.assertEqual(call["id"], "tool_synthetic")
        self.assertEqual(json.loads(call["function"]["arguments"]), {"path": "fixture.txt"})
        body["messages"].extend([first.json()["choices"][0]["message"],
                                 {"role": "tool", "tool_call_id": call["id"],
                                  "content": "nonce-synthetic"}])
        second = await self.client.post("/v1/chat/completions", headers=headers, json=body)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["choices"][0]["message"]["content"], "nonce-synthetic")
        upstream = FakeMessagesUpstream.calls
        self.assertEqual(upstream[0]["body"]["system"], [{"type": "text", "text": "Use the named fixture."}])
        self.assertEqual(upstream[0]["body"]["tools"][0]["input_schema"], tool["function"]["parameters"])
        self.assertEqual(upstream[1]["body"]["messages"][-1]["content"][0]["tool_use_id"],
                         "tool_synthetic")
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, first.headers["x-request-id"])
            attempt = session.query(AttemptFact).filter_by(request_id=request.id).one()
            event = session.get(UsageEvent, f"usage_{attempt.id}")
            self.assertEqual((request.entry_protocol, request.upstream_protocol),
                             ("openai_chat", "anthropic_messages"))
            self.assertEqual(event.billable_amount, "0.000071000000")
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "by_key"][key["id"]], "0.000142000000")

    async def test_chat_bridge_stream_maps_tools_usage_and_completion(self):
        key = self.store.create_key(self.account, "bridge-stream", ["coding-messages"])
        response = await self.client.post("/v1/chat/completions", headers={
            "Authorization": f"Bearer {key['key']}"}, json={
                "model": "coding-messages", "messages": [{"role": "user", "content": "hello"}],
                "max_completion_tokens": 128, "stream": True,
                "stream_options": {"include_usage": True}})
        self.assertEqual(response.status_code, 200)
        self.assertIn("data: [DONE]", response.text)
        chunks = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith("data: {")]
        self.assertEqual(chunks[0]["choices"][0]["delta"], {"role": "assistant"})
        self.assertEqual(chunks[-2]["choices"][0]["finish_reason"], "tool_calls")
        self.assertEqual(chunks[-1]["usage"], {"prompt_tokens": 15,
                                                "completion_tokens": 5, "total_tokens": 20})
        deltas = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
        self.assertEqual(deltas[1]["tool_calls"][0]["id"], "tool_synthetic")
        self.assertEqual(deltas[2]["tool_calls"][0]["function"]["arguments"],
                         '{"path":"fixture.txt"}')
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, response.headers["x-request-id"])
            attempt = session.query(AttemptFact).filter_by(request_id=request.id).one()
            self.assertEqual((attempt.status, attempt.usage_status), ("completed", "confirmed"))

    async def test_chat_bridge_incomplete_stream_has_no_done_or_charge(self):
        key = self.store.create_key(self.account, "bridge-incomplete", ["coding-messages"])
        response = await self.client.post("/v1/chat/completions", headers={
            "Authorization": f"Bearer {key['key']}"}, json={
                "model": "coding-messages", "messages": [{"role": "user", "content": "incomplete"}],
                "stream": True})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("data: [DONE]", response.text)
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers["x-request-id"]).one()
            event = session.get(UsageEvent, f"usage_{attempt.id}")
            self.assertEqual((attempt.status, attempt.usage_status), ("incomplete", "pending"))
            self.assertIsNone(event.billable_amount)

    async def test_chat_bridge_rejects_unmappable_input_before_upstream(self):
        headers = {"Authorization": f"Bearer {self.key['key']}"}
        bad_parameter = await self.client.post("/v1/chat/completions", headers=headers, json={
            "model": "coding-messages", "messages": [{"role": "user", "content": "hello"}],
            "response_format": {"type": "json_object"}})
        orphan_result = await self.client.post("/v1/chat/completions", headers=headers, json={
            "model": "coding-messages", "messages": [
                {"role": "tool", "tool_call_id": "missing", "content": "hello"}]})
        self.assertEqual((bad_parameter.status_code, orphan_result.status_code), (400, 400))
        self.assertFalse(FakeMessagesUpstream.calls)

    def test_bridge_groups_parallel_tool_results(self):
        request, _ = chat_to_messages({"model": "coding-messages", "messages": [
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "one", "type": "function", "function": {"name": "a", "arguments": "{}"}},
                {"id": "two", "type": "function", "function": {"name": "b", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "one", "content": "first"},
            {"role": "tool", "tool_call_id": "two", "content": "second"}]}, "upstream-model")
        self.assertEqual([block["tool_use_id"] for block in request["messages"][-1]["content"]],
                         ["one", "two"])
