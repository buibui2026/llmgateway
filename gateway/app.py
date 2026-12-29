"""Minimal Chat gateway for D2 OpenCode integration.

This prototype covers one virtual key, one model alias, and Chat Completions.
It is intentionally local-only until tenant identity and durable accounting exist.
"""

import asyncio
import json
import os
import secrets
import uuid
from collections import deque
from functools import lru_cache
from typing import Any, Dict

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from gateway.store import BillingConfigurationError, Store

app = FastAPI(title="LLM Gateway D2 prototype")
events = deque(maxlen=100)


def settings() -> Dict[str, str]:
    return {
        "key": os.getenv("GATEWAY_VIRTUAL_KEY", ""),
        "upstream_key": os.getenv("DEEPSEEK_API_KEY", ""),
        "upstream_url": os.getenv("GATEWAY_UPSTREAM_URL", "https://api.deepseek.com/chat/completions"),
        "upstream_model": os.getenv("GATEWAY_UPSTREAM_MODEL", "deepseek-flash"),
        "alias": os.getenv("GATEWAY_MODEL_ALIAS", "coding-main"),
        "upstream_extra_body": os.getenv("GATEWAY_UPSTREAM_EXTRA_BODY", "{}"),
        "database_url": os.getenv("GATEWAY_DATABASE_URL", ""),
        "key_pepper": os.getenv("GATEWAY_KEY_PEPPER", ""),
        "billing_price_version": os.getenv("GATEWAY_BILLING_PRICE_VERSION", ""),
        "provider_price_version": os.getenv("GATEWAY_PROVIDER_PRICE_VERSION", ""),
        "billing_currency": os.getenv("GATEWAY_BILLING_CURRENCY", ""),
    }


def require_key(authorization: str, configured: str) -> None:
    supplied = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    if not configured or not secrets.compare_digest(supplied, configured):
        raise HTTPException(status_code=401, detail="Invalid gateway key")


@lru_cache(maxsize=4)
def get_store(database_url: str, pepper: str) -> Store:
    return Store(database_url, pepper)


async def authorize(authorization: str, cfg: Dict[str, str], alias: str = ""):
    if not cfg["database_url"]:
        require_key(authorization, cfg["key"])
        return None, None
    supplied = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    try:
        store = get_store(cfg["database_url"], cfg["key_pepper"])
        identity = await run_in_threadpool(store.resolve_key, supplied)
    except (SQLAlchemyError, ValueError):
        raise HTTPException(status_code=503, detail="Identity store unavailable")
    if identity is None:
        raise HTTPException(status_code=401, detail="Invalid gateway key")
    if alias:
        try:
            allowed = await run_in_threadpool(store.resolve_key, supplied, alias)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Identity store unavailable")
        if allowed is None:
            raise HTTPException(status_code=403, detail="Model not allowed")
    return store, identity


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models")
async def models(authorization: str = Header(default="")) -> Dict[str, Any]:
    cfg = settings()
    store, _ = await authorize(authorization, cfg)
    if store is None:
        aliases = [cfg["alias"]]
    else:
        supplied = authorization.removeprefix("Bearer ")
        try:
            aliases = await run_in_threadpool(store.allowed_models, supplied)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Identity store unavailable")
    return {"object": "list", "data": [{"id": alias, "object": "model", "created": 0,
                                          "owned_by": "gateway"} for alias in aliases if alias == cfg["alias"]]}


@app.get("/_prototype/requests")
async def recent_requests(authorization: str = Header(default="")) -> Dict[str, Any]:
    cfg = settings()
    if cfg["database_url"]:
        raise HTTPException(status_code=404, detail="Prototype endpoint disabled")
    require_key(authorization, cfg["key"])
    return {"data": list(events)}


@app.post("/v1/chat/completions")
async def chat(request: Request, authorization: str = Header(default="")):
    cfg = settings()
    store, identity = await authorize(authorization, cfg)
    if not cfg["upstream_key"]:
        raise HTTPException(status_code=503, detail="Upstream credential is not configured")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if not isinstance(body, dict) or body.get("model") != cfg["alias"]:
        raise HTTPException(status_code=404, detail="Unknown model alias")
    if store is not None:
        await authorize(authorization, cfg, cfg["alias"])
    if not isinstance(body.get("messages"), list) or not body["messages"]:
        raise HTTPException(status_code=400, detail="messages must be a nonempty array")

    streamed = body.get("stream") is True
    upstream_body = dict(body)
    upstream_body["model"] = cfg["upstream_model"]
    try:
        extra_body = json.loads(cfg["upstream_extra_body"])
        if not isinstance(extra_body, dict) or set(extra_body) & {"model", "messages", "tools", "stream"}:
            raise ValueError("Invalid upstream extra body")
        upstream_body.update(extra_body)
    except ValueError:
        raise HTTPException(status_code=503, detail="Invalid upstream channel configuration")
    if store is None:
        request_id = f"req_{uuid.uuid4().hex}"
        attempt_id = f"att_{uuid.uuid4().hex}"
    else:
        try:
            request_id, attempt_id = await run_in_threadpool(
                store.start_attempt, identity, cfg["alias"], cfg["upstream_model"],
                cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
                cfg["billing_currency"] or None)
        except BillingConfigurationError:
            raise HTTPException(status_code=503, detail="Billing configuration unavailable")
        except ValueError:
            raise HTTPException(status_code=401, detail="Key or model no longer available")
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Request store unavailable")
    tool_result_ids = [item["tool_call_id"] for item in body["messages"]
                       if isinstance(item, dict) and isinstance(item.get("tool_call_id"), str)]
    record = {"request_id": request_id, "attempt_id": attempt_id,
              "alias": cfg["alias"], "upstream_model": cfg["upstream_model"],
              "stream": streamed, "status": "started", "usage_status": "pending", "usage": None,
              "tool_call_ids": [], "tool_result_ids": tool_result_ids}
    events.append(record)

    async def persist():
        if store is not None:
            await run_in_threadpool(store.finish_attempt, request_id, attempt_id,
                                    record["status"], record["usage"])

    headers = {"Authorization": f"Bearer {cfg['upstream_key']}", "Content-Type": "application/json"}
    client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15), trust_env=True)
    try:
        upstream = await client.send(client.build_request("POST", cfg["upstream_url"],
                                                           headers=headers, json=upstream_body), stream=True)
    except httpx.HTTPError:
        record["status"] = "upstream_connection_error"
        await client.aclose()
        await persist()
        return JSONResponse(status_code=502, content={"error": {"message": "Upstream connection failed", "type": "upstream_error"}},
                            headers={"X-Request-ID": request_id})

    response_headers = {"X-Request-ID": request_id}
    if upstream.status_code >= 400:
        record["status"] = f"upstream_http_{upstream.status_code}"
        await upstream.aclose()
        await client.aclose()
        await persist()
        return JSONResponse(status_code=upstream.status_code,
                            content={"error": {"message": "Upstream rejected request", "type": "upstream_error"}},
                            headers=response_headers)

    if streamed:
        async def chunks():
            pending = b""
            finished = False
            try:
                async for chunk in upstream.aiter_bytes():
                    if chunk:
                        pending += chunk
                        while b"\n" in pending:
                            line, pending = pending.split(b"\n", 1)
                            if line.startswith(b"data: "):
                                data = line[6:].strip()
                                if data == b"[DONE]":
                                    finished = True
                                else:
                                    try:
                                        item = json.loads(data)
                                        if isinstance(item, dict) and item.get("usage") is not None:
                                            record["usage"] = item["usage"]
                                            record["usage_status"] = "confirmed"
                                        for choice in item.get("choices", []) if isinstance(item, dict) else []:
                                            for call in choice.get("delta", {}).get("tool_calls", []):
                                                call_id = call.get("id")
                                                if isinstance(call_id, str) and call_id not in record["tool_call_ids"]:
                                                    record["tool_call_ids"].append(call_id)
                                    except ValueError:
                                        pass
                        if len(pending) > 1024 * 1024:
                            pending = b""
                        yield chunk
                record["status"] = "completed" if finished else "incomplete"
            except (httpx.HTTPError, GeneratorExit, asyncio.CancelledError):
                record["status"] = "incomplete"
                raise
            finally:
                await upstream.aclose()
                await client.aclose()
                await persist()

        return StreamingResponse(chunks(), media_type="text/event-stream", headers=response_headers)

    try:
        payload = await upstream.aread()
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise ValueError("Unexpected upstream response")
        record["usage"] = result.get("usage")
        record["usage_status"] = "confirmed" if record["usage"] is not None else "pending"
        for choice in result.get("choices", []):
            for call in choice.get("message", {}).get("tool_calls", []):
                call_id = call.get("id")
                if isinstance(call_id, str) and call_id not in record["tool_call_ids"]:
                    record["tool_call_ids"].append(call_id)
        record["status"] = "completed"
        result["model"] = cfg["alias"]
        return JSONResponse(content=result, headers=response_headers)
    except (ValueError, httpx.HTTPError):
        record["status"] = "invalid_upstream_response"
        return JSONResponse(status_code=502,
                            content={"error": {"message": "Invalid upstream response", "type": "upstream_error"}},
                            headers=response_headers)
    finally:
        await upstream.aclose()
        await client.aclose()
        await persist()
