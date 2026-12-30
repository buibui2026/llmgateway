"""Local gateway contract checks using a fake upstream; no provider charges."""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from gateway.app import app, events


class FakeUpstream(BaseHTTPRequestHandler):
    bodies = []
    calls = []
    omit_usage = False

    def log_message(self, *_args):
        pass

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        self.bodies.append(body)
        self.calls.append({"path": self.path, "authorization": self.headers.get("Authorization")})
        if body.get("stream"):
            data = (b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                    b'data: {"choices":[{"delta":{}}],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}\n\n'
                    b'data: [DONE]\n\n')
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if any(message.get("role") == "tool" for message in body["messages"]):
            message = {"role": "assistant", "content": "nonce-local-test"}
            reason = "stop"
        else:
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call_local", "type": "function", "function": {
                    "name": "read_fixture", "arguments": '{"path":"fixture.txt"}'}}]}
            reason = "tool_calls"
        result = {"id": "mock", "object": "chat.completion", "model": body["model"],
                  "choices": [{"index": 0, "message": message, "finish_reason": reason}],
                  "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
        if self.omit_usage:
            result.pop("usage")
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.previous = {name: os.environ.get(name) for name in (
            "GATEWAY_VIRTUAL_KEY", "DEEPSEEK_API_KEY", "GATEWAY_UPSTREAM_URL", "GATEWAY_UPSTREAM_MODEL")}
        os.environ.update({"GATEWAY_VIRTUAL_KEY": "test-virtual-key", "DEEPSEEK_API_KEY": "test-upstream-key",
                           "GATEWAY_UPSTREAM_URL": f"http://127.0.0.1:{cls.server.server_port}/chat/completions",
                           "GATEWAY_UPSTREAM_MODEL": "mock-model"})

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for name, value in cls.previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway")
        self.headers = {"Authorization": "Bearer test-virtual-key"}
        FakeUpstream.bodies.clear()
        FakeUpstream.calls.clear()
        events.clear()

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_auth_model_and_tool_round_trip(self):
        body = {"model": "coding-main", "messages": [{"role": "user", "content": "Read fixture.txt"}],
                "tools": [{"type": "function", "function": {"name": "read_fixture", "parameters": {"type": "object"}}}]}
        denied = await self.client.post("/v1/chat/completions", json=body)
        self.assertEqual(denied.status_code, 401)
        wrong = await self.client.post("/v1/chat/completions", headers=self.headers,
                                       json={**body, "model": "unknown"})
        self.assertEqual(wrong.status_code, 404)
        self.assertFalse(FakeUpstream.bodies)
        models = await self.client.get("/v1/models", headers=self.headers)
        self.assertEqual(models.json()["data"][0]["id"], "coding-main")
        first = await self.client.post("/v1/chat/completions", headers=self.headers, json=body)
        self.assertEqual(first.status_code, 200)
        call = first.json()["choices"][0]["message"]["tool_calls"][0]
        self.assertEqual(first.json()["model"], "coding-main")
        body["messages"].extend([first.json()["choices"][0]["message"],
                                 {"role": "tool", "tool_call_id": call["id"], "content": "nonce-local-test"}])
        second = await self.client.post("/v1/chat/completions", headers=self.headers, json=body)
        self.assertEqual(second.json()["choices"][0]["message"]["content"], "nonce-local-test")
        self.assertEqual(FakeUpstream.bodies[0]["model"], "mock-model")
        self.assertEqual(FakeUpstream.bodies[1]["messages"][-1]["tool_call_id"], call["id"])
        records = (await self.client.get("/_prototype/requests", headers=self.headers)).json()["data"]
        self.assertEqual(len(records), 2)
        self.assertNotEqual(records[0]["request_id"], records[1]["request_id"])
        self.assertEqual(records[0]["usage"]["total_tokens"], 15)
        self.assertEqual(records[0]["tool_call_ids"], [call["id"]])
        self.assertEqual(records[1]["tool_result_ids"], [call["id"]])

    async def test_sse_passthrough(self):
        response = await self.client.post("/v1/chat/completions", headers=self.headers,
                                          json={"model": "coding-main", "messages": [{"role": "user", "content": "hi"}],
                                                "stream": True})
        self.assertEqual(response.status_code, 200)
        self.assertIn("data: [DONE]", response.text)
        self.assertEqual(events[-1]["status"], "completed")
        self.assertEqual(events[-1]["usage_status"], "confirmed")
        self.assertEqual(events[-1]["usage"]["total_tokens"], 15)


if __name__ == "__main__":
    unittest.main()
