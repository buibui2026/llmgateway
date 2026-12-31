"""Text and client tool bridge from OpenAI Chat to Anthropic Messages."""

import asyncio
import json
import math
import os
import time
from typing import Any

import httpx
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from gateway.store import BillingConfigurationError, BudgetConfigurationError, BudgetExceeded
from gateway.budget import valid_output_cap
from gateway.errors import openai_budget_error
from gateway.recovery import start_heartbeat, stop_heartbeat


class UnsupportedBridge(ValueError):
    pass


def _text_content(value: Any):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(
            isinstance(block, dict) and block.get("type") == "text"
            and isinstance(block.get("text"), str) for block in value):
        return [{"type": "text", "text": block["text"]} for block in value]
    raise UnsupportedBridge("Only text content can be bridged")


def chat_to_messages(body: dict, upstream_model: str):
    allowed = {"model", "messages", "tools", "tool_choice", "stream", "stream_options",
               "max_completion_tokens", "max_tokens", "temperature", "top_p", "stop",
               "parallel_tool_calls", "n"}
    if set(body) - allowed:
        raise UnsupportedBridge("Unsupported Chat parameter")
    if not isinstance(body.get("messages"), list) or not body["messages"]:
        raise UnsupportedBridge("messages must be a nonempty array")
    if "n" in body and (isinstance(body["n"], bool) or body["n"] != 1):
        raise UnsupportedBridge("Only one choice is supported")
    if "stream" in body and not isinstance(body["stream"], bool):
        raise UnsupportedBridge("Invalid stream value")
    include_usage = False
    if "stream_options" in body:
        options = body["stream_options"]
        if (not isinstance(options, dict) or set(options) != {"include_usage"}
                or not isinstance(options["include_usage"], bool)):
            raise UnsupportedBridge("Unsupported stream_options")
        include_usage = options["include_usage"]
    cap = body.get("max_completion_tokens", body.get("max_tokens", 1024))
    if (isinstance(cap, bool) or not isinstance(cap, int) or cap < 1
            or ("max_tokens" in body and "max_completion_tokens" in body
                and body["max_tokens"] != body["max_completion_tokens"])):
        raise UnsupportedBridge("Invalid output token limit")
    out = {"model": upstream_model, "max_tokens": cap, "messages": []}
    system = []
    tool_ids = set()
    used_results = set()
    started_dialogue = False
    for message in body["messages"]:
        if not isinstance(message, dict) or not isinstance(message.get("role"), str):
            raise UnsupportedBridge("Invalid Chat message")
        if set(message) - {"role", "content", "tool_calls", "tool_call_id", "name"}:
            raise UnsupportedBridge("Unsupported Chat message field")
        role = message["role"]
        if role == "system":
            if started_dialogue or set(message) != {"role", "content"}:
                raise UnsupportedBridge("System messages must precede the dialogue")
            text = _text_content(message.get("content"))
            system.extend([{"type": "text", "text": text}] if isinstance(text, str) else text)
        elif role == "user":
            started_dialogue = True
            if set(message) != {"role", "content"}:
                raise UnsupportedBridge("Unsupported user message field")
            out["messages"].append({"role": "user", "content": _text_content(message["content"])})
        elif role == "assistant":
            started_dialogue = True
            if message.get("name") or message.get("tool_call_id"):
                raise UnsupportedBridge("Unsupported assistant message field")
            blocks = []
            content = message.get("content")
            if content is not None:
                text = _text_content(content)
                blocks.extend([{"type": "text", "text": text}] if isinstance(text, str) else text)
            calls = message.get("tool_calls", [])
            if not isinstance(calls, list):
                raise UnsupportedBridge("Invalid tool calls")
            for call in calls:
                if (not isinstance(call, dict) or call.get("type") != "function"
                        or not isinstance(call.get("id"), str) or not call["id"]
                        or call["id"] in tool_ids or not isinstance(call.get("function"), dict)
                        or not isinstance(call["function"].get("name"), str)
                        or not isinstance(call["function"].get("arguments"), str)):
                    raise UnsupportedBridge("Invalid tool call")
                try:
                    arguments = json.loads(call["function"]["arguments"])
                except ValueError:
                    raise UnsupportedBridge("Invalid tool arguments")
                if not isinstance(arguments, dict):
                    raise UnsupportedBridge("Tool arguments must be an object")
                tool_ids.add(call["id"])
                blocks.append({"type": "tool_use", "id": call["id"],
                               "name": call["function"]["name"], "input": arguments})
            if not blocks:
                raise UnsupportedBridge("Empty assistant message")
            out["messages"].append({"role": "assistant", "content": blocks})
        elif role == "tool":
            started_dialogue = True
            call_id = message.get("tool_call_id")
            if (set(message) != {"role", "tool_call_id", "content"}
                    or not isinstance(call_id, str) or call_id not in tool_ids
                    or call_id in used_results):
                raise UnsupportedBridge("Unmatched tool result")
            used_results.add(call_id)
            result = {"type": "tool_result", "tool_use_id": call_id,
                      "content": _text_content(message["content"])}
            if out["messages"] and out["messages"][-1]["role"] == "user" and isinstance(
                    out["messages"][-1]["content"], list) and all(
                    isinstance(block, dict) and block.get("type") == "tool_result"
                    for block in out["messages"][-1]["content"]):
                out["messages"][-1]["content"].append(result)
            else:
                out["messages"].append({"role": "user", "content": [result]})
        else:
            raise UnsupportedBridge("Unsupported Chat role")
    if not out["messages"]:
        raise UnsupportedBridge("A dialogue message is required")
    if system:
        out["system"] = system
    if "tools" in body:
        if not isinstance(body["tools"], list) or not body["tools"]:
            raise UnsupportedBridge("Invalid tools")
        tools = []
        for tool in body["tools"]:
            function = tool.get("function") if isinstance(tool, dict) else None
            if (not isinstance(function, dict) or tool.get("type") != "function"
                    or not isinstance(function.get("name"), str) or not function["name"]
                    or not isinstance(function.get("parameters"), dict)
                    or set(tool) != {"type", "function"}
                    or set(function) - {"name", "description", "parameters"}):
                raise UnsupportedBridge("Unsupported tool definition")
            converted = {"name": function["name"], "input_schema": function["parameters"]}
            if "description" in function:
                converted["description"] = function["description"]
            tools.append(converted)
        out["tools"] = tools
    if "tool_choice" in body:
        choice = body["tool_choice"]
        if choice in ("auto", "none", "required"):
            if choice == "required" and "tools" not in out:
                raise UnsupportedBridge("Required tool_choice needs tools")
            if "tools" in out:
                out["tool_choice"] = {"type": "any" if choice == "required" else choice}
        elif (isinstance(choice, dict) and choice.get("type") == "function"
              and isinstance(choice.get("function"), dict)
              and isinstance(choice["function"].get("name"), str)):
            if choice["function"]["name"] not in {tool["name"] for tool in out.get("tools", [])}:
                raise UnsupportedBridge("Selected tool is not declared")
            out["tool_choice"] = {"type": "tool", "name": choice["function"]["name"]}
        else:
            raise UnsupportedBridge("Unsupported tool_choice")
    if "parallel_tool_calls" in body:
        if not isinstance(body["parallel_tool_calls"], bool):
            raise UnsupportedBridge("Invalid parallel_tool_calls")
        if not body["parallel_tool_calls"] and "tools" in out:
            out.setdefault("tool_choice", {"type": "auto"})["disable_parallel_tool_use"] = True
    for field in ("temperature", "top_p"):
        if field in body:
            value = body[field]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not 0 <= value <= (2 if field == "temperature" else 1)
                    or not math.isfinite(value)):
                raise UnsupportedBridge(f"Invalid {field}")
            out[field] = value
    if "stop" in body:
        stop = body["stop"]
        if isinstance(stop, str) and stop:
            out["stop_sequences"] = [stop]
        elif isinstance(stop, list) and stop and all(isinstance(item, str) and item for item in stop):
            out["stop_sequences"] = stop
        else:
            raise UnsupportedBridge("Invalid stop sequences")
    if body.get("stream") is True:
        out["stream"] = True
    return out, include_usage


def chat_usage(raw):
    if not isinstance(raw, dict):
        return None
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
            "output_tokens")
    values = [raw.get(keys[0]), raw.get(keys[1], 0), raw.get(keys[2], 0), raw.get(keys[3])]
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in values):
        return None
    prompt = values[0] + values[1] + values[2]
    return {"prompt_tokens": prompt, "completion_tokens": values[3],
            "total_tokens": prompt + values[3]}


def finish_reason(reason):
    reasons = {"tool_use": "tool_calls", "end_turn": "stop",
               "stop_sequence": "stop", "max_tokens": "length"}
    if reason not in reasons:
        raise UnsupportedBridge("Unsupported Messages stop reason")
    return reasons[reason]


def messages_to_chat(result: dict, alias: str):
    if (not isinstance(result, dict) or result.get("type") != "message"
            or not isinstance(result.get("content"), list)):
        raise UnsupportedBridge("Invalid Messages response")
    texts = []
    calls = []
    for block in result["content"]:
        if not isinstance(block, dict):
            raise UnsupportedBridge("Invalid Messages content block")
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
        elif (block.get("type") == "tool_use" and isinstance(block.get("id"), str)
              and isinstance(block.get("name"), str) and isinstance(block.get("input"), dict)):
            calls.append({"id": block["id"], "type": "function", "function": {
                "name": block["name"], "arguments": json.dumps(block["input"], separators=(",", ":"),
                                                     ensure_ascii=False)}})
        else:
            raise UnsupportedBridge("Unsupported Messages content block")
    message = {"role": "assistant", "content": "".join(texts) if texts else None}
    if calls:
        message["tool_calls"] = calls
    return {"id": result.get("id", ""), "object": "chat.completion",
            "created": int(time.time()), "model": alias,
            "choices": [{"index": 0, "message": message,
                         "finish_reason": finish_reason(result.get("stop_reason"))}],
            "usage": chat_usage(result.get("usage"))}


def _chunk(message_id, alias, delta, reason=None, usage=None):
    data = {"id": message_id, "object": "chat.completion.chunk", "created": int(time.time()),
            "model": alias, "choices": ([{"index": 0, "delta": delta,
                                           "finish_reason": reason}] if delta is not None else []),
            "usage": usage}
    return b"data: " + json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode() + b"\n\n"


def _error(status, message, request_id=None):
    headers = {"X-Request-ID": request_id} if request_id else {}
    return JSONResponse(status_code=status, content={"error": {
        "type": "invalid_request_error" if status == 400 else "upstream_error",
        "message": message}}, headers=headers)


async def proxy_chat_to_messages(store, identity, cfg, route, alias, body):
    try:
        upstream_body, include_usage = chat_to_messages(body, route["upstream_model"])
    except UnsupportedBridge as exc:
        return _error(400, str(exc))
    extra = route["extra_body"]
    if not isinstance(extra, dict) or set(extra) & set(upstream_body):
        return _error(503, "Invalid channel configuration")
    upstream_body.update(extra)
    if cfg["budget_mode"] != "0" and not valid_output_cap(upstream_body.get("max_tokens")):
        return _error(400, "A bounded output token limit is required")
    credential = os.getenv(route["credential_env"], "")
    if not credential:
        return _error(503, "Upstream credential is not configured")
    try:
        request_id, attempt_id = await run_in_threadpool(
            store.start_attempt, identity, alias, route["upstream_model"],
            cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
            cfg["billing_currency"] or None, cfg["price_schedule_mode"] == "1",
            None, route["route_id"], route["provider_type"], "openai_chat", "anthropic_messages",
            budget_enabled=cfg["budget_mode"] != "0",
            max_output_tokens=upstream_body.get("max_tokens"))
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

    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    if route["auth_mode"] == "x-api-key":
        headers["x-api-key"] = credential
    else:
        headers["Authorization"] = f"Bearer {credential}"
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
            message_id = request_id
            initial_usage = {}
            final_usage = None
            reason = None
            block_to_tool = {}
            started = stopped = failed = False
            try:
                async for chunk in upstream.aiter_bytes():
                    pending = (pending + chunk).replace(b"\r\n", b"\n")
                    if len(pending) > 1024 * 1024:
                        raise UnsupportedBridge("Oversized SSE frame")
                    while b"\n\n" in pending:
                        frame, pending = pending.split(b"\n\n", 1)
                        data_lines = [line[5:].lstrip() for line in frame.split(b"\n")
                                      if line.startswith(b"data:")]
                        if not data_lines:
                            continue
                        try:
                            event = json.loads(b"\n".join(data_lines))
                        except ValueError:
                            raise UnsupportedBridge("Invalid Messages SSE data")
                        if not isinstance(event, dict):
                            raise UnsupportedBridge("Invalid Messages SSE event")
                        kind = event.get("type")
                        if kind == "message_start":
                            message = event.get("message")
                            if not isinstance(message, dict) or started:
                                raise UnsupportedBridge("Invalid message_start")
                            started = True
                            message_id = message.get("id") or request_id
                            initial_usage = message.get("usage") or {}
                            yield _chunk(message_id, alias, {"role": "assistant"})
                        elif kind == "content_block_start":
                            index, block = event.get("index"), event.get("content_block")
                            if not isinstance(index, int) or not isinstance(block, dict):
                                raise UnsupportedBridge("Invalid content block")
                            if block.get("type") == "text":
                                if block.get("text"):
                                    yield _chunk(message_id, alias, {"content": block["text"]})
                            elif block.get("type") == "tool_use":
                                if not isinstance(block.get("id"), str) or not isinstance(block.get("name"), str):
                                    raise UnsupportedBridge("Invalid tool_use block")
                                tool_index = len(block_to_tool)
                                block_to_tool[index] = tool_index
                                initial_args = block.get("input") or {}
                                if not isinstance(initial_args, dict):
                                    raise UnsupportedBridge("Invalid tool input")
                                args = (json.dumps(initial_args, separators=(",", ":"))
                                        if initial_args else "")
                                yield _chunk(message_id, alias, {"tool_calls": [{
                                    "index": tool_index, "id": block["id"], "type": "function",
                                    "function": {"name": block["name"], "arguments": args}}]})
                            else:
                                raise UnsupportedBridge("Unsupported Messages content block")
                        elif kind == "content_block_delta":
                            index, delta = event.get("index"), event.get("delta")
                            if not isinstance(index, int) or not isinstance(delta, dict):
                                raise UnsupportedBridge("Invalid content delta")
                            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                                yield _chunk(message_id, alias, {"content": delta["text"]})
                            elif (delta.get("type") == "input_json_delta" and
                                  isinstance(delta.get("partial_json"), str) and index in block_to_tool):
                                yield _chunk(message_id, alias, {"tool_calls": [{
                                    "index": block_to_tool[index],
                                    "function": {"arguments": delta["partial_json"]}}]})
                            else:
                                raise UnsupportedBridge("Unsupported Messages delta")
                        elif kind == "message_delta":
                            delta = event.get("delta") or {}
                            if isinstance(delta, dict) and delta.get("stop_reason") is not None:
                                reason = delta["stop_reason"]
                            if isinstance(event.get("usage"), dict):
                                final_usage = event["usage"]
                        elif kind == "content_block_stop":
                            continue
                        elif kind == "message_stop":
                            stopped = True
                            break
                        elif kind == "ping":
                            continue
                        else:
                            failed = True
                            break
                    if stopped or failed:
                        break
                if started and stopped and not failed:
                    mapped_reason = finish_reason(reason)
                    if final_usage is not None:
                        record["usage"] = {**initial_usage, **final_usage}
                    record["status"] = "completed"
                    yield _chunk(message_id, alias, {}, mapped_reason)
                    if include_usage:
                        yield _chunk(message_id, alias, None, usage=chat_usage(record["usage"]))
                    yield b"data: [DONE]\n\n"
                else:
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
        converted = messages_to_chat(result, alias)
        record["usage"] = result.get("usage")
        record["status"] = "completed"
        return JSONResponse(content=converted, headers=response_headers)
    except (ValueError, httpx.HTTPError):
        record["status"] = "invalid_upstream_response"
        return _error(502, "Invalid upstream response", request_id)
    finally:
        await upstream.aclose()
        await client.aclose()
        await persist()
