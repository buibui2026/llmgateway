"""Native OpenAI Responses route with durable attempt and usage facts."""

import asyncio
import json
import math
import os

import httpx
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from gateway.store import BillingConfigurationError, BudgetConfigurationError, BudgetExceeded
from gateway.budget import valid_output_cap
from gateway.errors import openai_budget_error
from gateway.recovery import start_heartbeat, stop_heartbeat


class InvalidResponsesInput(ValueError):
    pass


def _text_content(content):
    if isinstance(content, str):
        return True
    return (isinstance(content, list) and bool(content) and all(
        isinstance(part, dict) and part.get("type") in ("input_text", "output_text")
        and isinstance(part.get("text"), str) for part in content))


def validate_responses_input(body):
    allowed = {"model", "input", "instructions", "tools", "tool_choice", "stream",
               "max_output_tokens", "store", "temperature", "top_p", "parallel_tool_calls"}
    if set(body) - allowed:
        raise InvalidResponsesInput("Unsupported Responses parameter")
    if body.get("store", False) is not False:
        raise InvalidResponsesInput("Server-side response storage is not supported")
    if "stream" in body and not isinstance(body["stream"], bool):
        raise InvalidResponsesInput("Invalid stream value")
    if "parallel_tool_calls" in body and not isinstance(body["parallel_tool_calls"], bool):
        raise InvalidResponsesInput("Invalid parallel_tool_calls")
    if "instructions" in body and not isinstance(body["instructions"], str):
        raise InvalidResponsesInput("Invalid instructions")
    if "max_output_tokens" in body:
        value = body["max_output_tokens"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise InvalidResponsesInput("Invalid max_output_tokens")
    for field in ("temperature", "top_p"):
        if field in body:
            value = body[field]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not 0 <= value <= (2 if field == "temperature" else 1)
                    or not math.isfinite(value)):
                raise InvalidResponsesInput(f"Invalid {field}")
    items = body.get("input")
    if isinstance(items, str):
        if not items:
            raise InvalidResponsesInput("input must not be empty")
    elif isinstance(items, list) and items:
        calls = set()
        results = set()
        for item in items:
            if not isinstance(item, dict):
                raise InvalidResponsesInput("Invalid input item")
            kind = item.get("type")
            if kind in (None, "message") and item.get("role") in (
                    "user", "assistant", "system", "developer"):
                if not _text_content(item.get("content")):
                    raise InvalidResponsesInput("Only text message content is supported")
            elif kind == "function_call":
                call_id = item.get("call_id")
                if (not isinstance(call_id, str) or not call_id or call_id in calls
                        or not isinstance(item.get("name"), str)
                        or not isinstance(item.get("arguments"), (str, dict))):
                    raise InvalidResponsesInput("Invalid function_call")
                calls.add(call_id)
            elif kind == "function_call_output":
                call_id = item.get("call_id")
                if call_id not in calls or call_id in results or not _text_content(item.get("output")):
                    raise InvalidResponsesInput("Unmatched function_call_output")
                results.add(call_id)
            else:
                raise InvalidResponsesInput("Unsupported input item")
    else:
        raise InvalidResponsesInput("input must be text or a nonempty array")
    if "tools" in body:
        if not isinstance(body["tools"], list) or not body["tools"]:
            raise InvalidResponsesInput("Invalid tools")
        for tool in body["tools"]:
            if (not isinstance(tool, dict) or tool.get("type") != "function"
                    or not isinstance(tool.get("name"), str) or not tool["name"]
                    or ("parameters" in tool and not isinstance(tool["parameters"], dict))
                    or set(tool) - {"type", "name", "description", "parameters", "strict"}
                    or ("strict" in tool and not isinstance(tool["strict"], bool))
                    or ("description" in tool and not isinstance(tool["description"], str))):
                raise InvalidResponsesInput("Only function tools are supported")
    if "tool_choice" in body:
        choice = body["tool_choice"]
        if choice in ("auto", "none", "required"):
            if choice == "required" and "tools" not in body:
                raise InvalidResponsesInput("Required tool_choice needs tools")
        elif (isinstance(choice, dict) and choice.get("type") == "function"
              and isinstance(choice.get("name"), str)
              and choice["name"] in {tool["name"] for tool in body.get("tools", [])}):
            pass
        else:
            raise InvalidResponsesInput("Unsupported tool_choice")


def _error(status, message, request_id=None):
    headers = {"X-Request-ID": request_id} if request_id else {}
    return JSONResponse(status_code=status, content={"error": {
        "type": "invalid_request_error" if status == 400 else "upstream_error",
        "message": message}}, headers=headers)


async def proxy_responses(store, identity, cfg, route, alias, body):
    try:
        validate_responses_input(body)
    except InvalidResponsesInput as exc:
        return _error(400, str(exc))
    if cfg["budget_mode"] != "0" and not valid_output_cap(body.get("max_output_tokens")):
        return _error(400, "A bounded max_output_tokens is required")
    extra = route["extra_body"]
    if not isinstance(extra, dict) or set(extra) & set(body):
        return _error(503, "Invalid channel configuration")
    key = os.getenv(route["credential_env"], "")
    if not key:
        return _error(503, "Upstream credential is not configured")
    upstream_body = {**body, **extra, "model": route["upstream_model"], "store": False}
    try:
        request_id, attempt_id = await run_in_threadpool(
            store.start_attempt, identity, alias, route["upstream_model"],
            cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
            cfg["billing_currency"] or None, cfg["price_schedule_mode"] == "1",
            None, route["route_id"], route["provider_type"], "openai_responses",
            budget_enabled=cfg["budget_mode"] != "0",
            max_output_tokens=upstream_body.get("max_output_tokens"))
    except BudgetExceeded:
        return openai_budget_error()
    except BudgetConfigurationError:
        return _error(503, "Budget configuration unavailable")
    except BillingConfigurationError:
        return _error(503, "Billing configuration unavailable")
    except ValueError:
        return _error(401, "Key or route no longer available")
    except SQLAlchemyError:
        return _error(503, "Request store unavailable")
    record = {"status": "started", "usage": None}
    heartbeat = start_heartbeat(store, attempt_id)

    async def persist():
        await stop_heartbeat(heartbeat)
        await run_in_threadpool(store.finish_attempt, request_id, attempt_id,
                                record["status"], record["usage"])

    headers = {"Content-Type": "application/json"}
    if route["auth_mode"] == "x-api-key":
        headers["x-api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15), trust_env=True)
    response_headers = {"X-Request-ID": request_id}
    try:
        upstream = await client.send(client.build_request(
            "POST", route["url"], headers=headers, json=upstream_body), stream=True)
    except httpx.HTTPError:
        record["status"] = "upstream_connection_error"
        await client.aclose()
        await persist()
        return _error(502, "Upstream connection failed", request_id)
    if upstream.status_code >= 400:
        record["status"] = f"upstream_http_{upstream.status_code}"
        await upstream.aclose()
        await client.aclose()
        await persist()
        return _error(upstream.status_code, "Upstream rejected request", request_id)
    if body.get("stream") is True:
        async def chunks():
            pending = b""
            terminal = None
            try:
                async for chunk in upstream.aiter_bytes():
                    pending = (pending + chunk).replace(b"\r\n", b"\n")
                    if len(pending) > 1024 * 1024:
                        raise ValueError("Oversized Responses SSE frame")
                    while b"\n\n" in pending:
                        frame, pending = pending.split(b"\n\n", 1)
                        data_lines = [line[5:].lstrip() for line in frame.split(b"\n")
                                      if line.startswith(b"data:")]
                        if not data_lines:
                            yield frame + b"\n\n"
                            continue
                        event = json.loads(b"\n".join(data_lines))
                        if not isinstance(event, dict):
                            raise ValueError("Invalid Responses SSE event")
                        kind = event.get("type")
                        response = event.get("response")
                        if isinstance(response, dict):
                            response["model"] = alias
                            frame = b"\n".join(line for line in frame.split(b"\n")
                                               if not line.startswith(b"data:"))
                            frame += b"\ndata: " + json.dumps(event, separators=(",", ":")).encode()
                        if kind in ("response.completed", "response.incomplete", "response.failed"):
                            terminal = kind
                            if isinstance(response, dict):
                                record["usage"] = response.get("usage")
                            record["status"] = kind.removeprefix("response.")
                        elif kind == "error":
                            record["status"] = "upstream_error"
                            terminal = kind
                        yield frame + b"\n\n"
                        if terminal:
                            break
                    if terminal:
                        break
                if terminal is None:
                    record["status"] = "incomplete"
            except (httpx.HTTPError, ValueError):
                record["status"] = "incomplete"
            except (GeneratorExit, asyncio.CancelledError):
                record["status"] = "incomplete"
                raise
            finally:
                await upstream.aclose()
                await client.aclose()
                await persist()

        return StreamingResponse(chunks(), media_type="text/event-stream", headers=response_headers)

    try:
        result = json.loads(await upstream.aread())
        if (not isinstance(result, dict) or result.get("object") != "response"
                or result.get("status") not in ("completed", "incomplete", "failed")
                or not isinstance(result.get("output"), list)):
            raise ValueError("Invalid Responses object")
        record["usage"] = result.get("usage")
        record["status"] = result["status"]
        result["model"] = alias
        return JSONResponse(content=result, headers=response_headers)
    except (ValueError, httpx.HTTPError):
        record["status"] = "invalid_upstream_response"
        return _error(502, "Invalid upstream response", request_id)
    finally:
        await upstream.aclose()
        await client.aclose()
        await persist()
