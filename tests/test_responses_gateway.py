"""Responses native route: Key scope, tools, SSE terminal, and billing facts."""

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
from gateway.billing import billing_summary, create_price_version, normalize_responses_usage
from gateway.budget import set_budget_policy
from gateway.store import AttemptFact, RequestFact, Store, UsageEvent


class FakeResponsesUpstream(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append({"path": self.path, "body": body,
                           "auth": self.headers.get("Authorization")})
        usage = {"input_tokens": 12, "input_tokens_details": {"cached_tokens": 2},
                 "output_tokens": 5, "total_tokens": 17}
        if body.get("stream"):
            response = {"id": "resp_synthetic", "object": "response", "model": body["model"],
                        "status": "in_progress", "output": [], "usage": None}
            frames = [
                {"type": "response.created", "sequence_number": 0, "response": response},
                {"type": "response.output_item.added", "sequence_number": 1,
                 "item": {"type": "function_call", "call_id": "call_synthetic",
                          "name": "read_fixture", "arguments": ""}},
                {"type": "response.function_call_arguments.delta", "sequence_number": 2,
                 "item_id": "fc_synthetic", "delta": '{"path":"fixture.txt"}'},
                {"type": "response.function_call_arguments.done", "sequence_number": 3,
                 "item_id": "fc_synthetic", "arguments": '{"path":"fixture.txt"}'}]
            if body.get("instructions") != "omit terminal":
                status = ("incomplete" if body.get("instructions") == "terminal incomplete"
                          else "failed" if body.get("instructions") == "terminal failed"
                          else "completed")
                frames.append({"type": f"response.{status}", "sequence_number": 4,
                               "response": {**response, "status": status, "usage": usage,
                                            "output": [{"type": "function_call",
                                                        "call_id": "call_synthetic",
                                                        "name": "read_fixture",
                                                        "arguments": '{"path":"fixture.txt"}'}]}})
            data = b"".join((f"event: {item['type']}\ndata: " + json.dumps(item) + "\n\n").encode()
                            for item in frames)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        has_output = any(isinstance(item, dict) and item.get("type") == "function_call_output"
                         for item in body["input"] if isinstance(body["input"], list))
        output = ([{"id": "msg_synthetic", "type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "nonce-synthetic"}]}]
                  if has_output or not body.get("tools") else
                  [{"id": "fc_synthetic", "type": "function_call", "call_id": "call_synthetic",
                    "name": "read_fixture", "arguments": '{"path":"fixture.txt"}',
                    "status": "completed"}])
        result = {"id": "resp_synthetic", "object": "response", "model": body["model"],
                  "status": "completed", "output": output, "usage": usage}
        if body.get("instructions") == "missing usage":
            result["usage"] = None
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ResponsesGatewayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.database_url = f"sqlite:///{Path(cls.tmp.name) / 'responses.db'}"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeResponsesUpstream)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        names = ("GATEWAY_DATABASE_URL", "GATEWAY_KEY_PEPPER", "RESPONSES_TEST_KEY",
                 "GATEWAY_BILLING_PRICE_VERSION", "GATEWAY_PROVIDER_PRICE_VERSION",
                 "GATEWAY_BILLING_CURRENCY", "GATEWAY_PRICE_SCHEDULE_MODE", "GATEWAY_BUDGET_MODE")
        cls.previous = {name: os.environ.get(name) for name in names}
        os.environ.update({"GATEWAY_DATABASE_URL": cls.database_url,
                           "GATEWAY_KEY_PEPPER": "r" * 32,
                           "RESPONSES_TEST_KEY": "test-upstream-responses-key",
                           "GATEWAY_BILLING_PRICE_VERSION": "responses_customer",
                           "GATEWAY_PROVIDER_PRICE_VERSION": "responses_provider",
                           "GATEWAY_BILLING_CURRENCY": "CNY",
                           "GATEWAY_PRICE_SCHEDULE_MODE": "0", "GATEWAY_BUDGET_MODE": "0"})
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        cls.store = Store(cls.database_url, "r" * 32)
        rates = {"input_uncached": "2", "input_cache_read": "1", "output": "8"}
        create_price_version(cls.store, "responses_customer", "CNY", rates)
        create_price_version(cls.store, "responses_provider", "CNY", rates)
        cls.store.create_alias("coding-responses")
        channel = cls.store.create_channel(
            "mock-responses", f"http://127.0.0.1:{cls.server.server_port}/v1/responses",
            "RESPONSES_TEST_KEY")
        cls.route = cls.store.create_route("coding-responses", channel, "mock-responses-model",
                                           protocol="openai_responses")
        cls.tenant = cls.store.create_tenant("responses")
        cls.account = cls.store.create_account(cls.tenant, "dev")
        cls.key = cls.store.create_key(cls.account, "responses", ["coding-responses"])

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
        FakeResponsesUpstream.calls.clear()

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_budget_blocks_responses_before_upstream(self):
        tenant = self.store.create_tenant("responses-budget")
        account = self.store.create_account(tenant, "dev")
        key = self.store.create_key(account, "budget", ["coding-responses"])
        set_budget_policy(self.store, "tenant", tenant, "limited", "CNY", "0",
                          "daily", "Asia/Shanghai")
        os.environ["GATEWAY_BUDGET_MODE"] = "1"
        try:
            response = await self.client.post("/v1/responses", headers=self.headers(key),
                                              json=self.body())
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.json()["error"]["code"], "budget_exceeded")
            self.assertEqual(FakeResponsesUpstream.calls, [])
        finally:
            os.environ["GATEWAY_BUDGET_MODE"] = "0"

    def headers(self, key=None):
        return {"Authorization": f"Bearer {(key or self.key)['key']}"}

    def body(self, **extra):
        return {"model": "coding-responses", "input": [{"role": "user",
                "content": "Read fixture.txt"}], "max_output_tokens": 128, **extra}

    async def test_text_function_round_trip_and_ledger(self):
        key = self.store.create_key(self.account, "responses-loop", ["coding-responses"])
        listed = await self.client.get("/v1/models", headers=self.headers(key))
        self.assertEqual([item["id"] for item in listed.json()["data"]], ["coding-responses"])
        tools = [{"type": "function", "name": "read_fixture", "parameters": {
            "type": "object", "properties": {"path": {"type": "string"}}}, "strict": True}]
        first = await self.client.post("/v1/responses", headers=self.headers(key),
                                       json=self.body(tools=tools, store=False))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["model"], "coding-responses")
        call = first.json()["output"][0]
        self.assertEqual(call["call_id"], "call_synthetic")
        next_body = self.body(tools=tools, store=False)
        next_body["input"].extend([call, {"type": "function_call_output",
                                         "call_id": call["call_id"], "output": "nonce-synthetic"}])
        second = await self.client.post("/v1/responses", headers=self.headers(key), json=next_body)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["output"][0]["content"][0]["text"], "nonce-synthetic")
        self.assertEqual(FakeResponsesUpstream.calls[0]["auth"], "Bearer test-upstream-responses-key")
        self.assertFalse(FakeResponsesUpstream.calls[0]["body"]["store"])
        self.assertEqual(FakeResponsesUpstream.calls[1]["body"]["input"][-1]["call_id"],
                         "call_synthetic")
        with Session(self.store.engine) as session:
            request = session.get(RequestFact, first.headers["x-request-id"])
            attempt = session.query(AttemptFact).filter_by(request_id=request.id).one()
            event = session.get(UsageEvent, f"usage_{attempt.id}")
            self.assertEqual((request.entry_protocol, request.upstream_protocol, request.route_id),
                             ("openai_responses", "openai_responses", self.route))
            self.assertEqual(event.usage, {"input_uncached": 10, "input_cache_read": 2,
                                            "input_cache_write": 0, "output": 5})
        self.assertEqual(billing_summary(self.store, self.tenant, self.account, "CNY")[
            "by_key"][key["id"]], "0.000124000000")

    async def test_stream_preserves_call_ids_and_terminal_usage(self):
        key = self.store.create_key(self.account, "responses-stream", ["coding-responses"])
        response = await self.client.post("/v1/responses", headers=self.headers(key),
                                          json=self.body(stream=True))
        self.assertEqual(response.status_code, 200)
        self.assertIn("response.function_call_arguments.delta", response.text)
        self.assertIn("call_synthetic", response.text)
        self.assertNotIn("data: [DONE]", response.text)
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith("data: {")]
        self.assertEqual(events[0]["response"]["model"], "coding-responses")
        self.assertEqual(events[-1]["type"], "response.completed")
        self.assertEqual(events[-1]["response"]["model"], "coding-responses")
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers["x-request-id"]).one()
            self.assertEqual((attempt.status, attempt.usage_status), ("completed", "confirmed"))
            self.assertEqual(attempt.usage["output_tokens"], 5)

    async def test_plain_text_input_shortcut(self):
        response = await self.client.post("/v1/responses", headers=self.headers(), json={
            "model": "coding-responses", "input": "hello"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(FakeResponsesUpstream.calls[0]["body"]["input"], "hello")
        self.assertFalse(FakeResponsesUpstream.calls[0]["body"]["store"])

    async def test_missing_terminal_or_usage_stays_pending(self):
        key = self.store.create_key(self.account, "responses-pending", ["coding-responses"])
        no_terminal = await self.client.post("/v1/responses", headers=self.headers(key),
                                             json=self.body(stream=True, instructions="omit terminal"))
        no_usage = await self.client.post("/v1/responses", headers=self.headers(key),
                                          json=self.body(instructions="missing usage"))
        self.assertEqual((no_terminal.status_code, no_usage.status_code), (200, 200))
        with Session(self.store.engine) as session:
            attempts = [session.query(AttemptFact).filter_by(request_id=response.headers[
                "x-request-id"]).one() for response in (no_terminal, no_usage)]
            self.assertEqual([(a.status, a.usage_status) for a in attempts],
                             [("incomplete", "pending"), ("completed", "pending")])

    async def test_terminal_incomplete_keeps_known_usage(self):
        key = self.store.create_key(self.account, "responses-incomplete", ["coding-responses"])
        response = await self.client.post("/v1/responses", headers=self.headers(key),
                                          json=self.body(stream=True, instructions="terminal incomplete"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("response.incomplete", response.text)
        with Session(self.store.engine) as session:
            attempt = session.query(AttemptFact).filter_by(
                request_id=response.headers["x-request-id"]).one()
            event = session.get(UsageEvent, f"usage_{attempt.id}")
            self.assertEqual((attempt.status, attempt.usage_status), ("incomplete", "confirmed"))
            self.assertEqual(event.billable_amount, "0.000062000000")

    async def test_auth_and_unsupported_fields_never_reach_upstream(self):
        denied = await self.client.post("/v1/responses", json=self.body())
        stored = await self.client.post("/v1/responses", headers=self.headers(),
                                        json=self.body(store=True))
        orphan = await self.client.post("/v1/responses", headers=self.headers(), json=self.body(
            input=[{"type": "function_call_output", "call_id": "missing", "output": "text"}]))
        server_state = await self.client.post("/v1/responses", headers=self.headers(),
                                              json=self.body(previous_response_id="resp_unknown"))
        chat_to_responses = await self.client.post("/v1/chat/completions", headers=self.headers(),
                                                   json={"model": "coding-responses", "messages": [
                                                       {"role": "user", "content": "hello"}]})
        self.assertEqual((denied.status_code, stored.status_code, orphan.status_code,
                          server_state.status_code, chat_to_responses.status_code),
                         (401, 400, 400, 400, 400))
        self.assertFalse(FakeResponsesUpstream.calls)

    def test_responses_usage_rejects_inconsistent_cache_or_server_tools(self):
        raw = {"input_tokens": 12, "input_tokens_details": {"cached_tokens": 2,
               "cache_write_tokens": 3}, "output_tokens": 5, "total_tokens": 17}
        self.assertEqual(normalize_responses_usage(raw), {"input_uncached": 7,
                         "input_cache_read": 2, "input_cache_write": 3, "output": 5})
        self.assertIsNone(normalize_responses_usage({**raw, "total_tokens": 18}))
        self.assertIsNone(normalize_responses_usage({**raw,
            "server_tool_use": {"web_search_requests": 1}}))
