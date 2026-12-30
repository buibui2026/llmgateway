"""Local Chat gateway with database-backed identity, billing, and account views."""

import asyncio
import json
import os
import re
import secrets
import uuid
from collections import deque
from functools import lru_cache
from typing import Any, Dict

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from gateway.store import BillingConfigurationError, IdempotencyConflict, Store
from gateway.billing import billing_summary

app = FastAPI(title="LLM Gateway local service slice")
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
        "price_schedule_mode": os.getenv("GATEWAY_PRICE_SCHEDULE_MODE", "0"),
        "admin_cookie_secure": os.getenv("GATEWAY_ADMIN_COOKIE_SECURE", "1"),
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


def admin_error(status: int, code: str, message: str):
    request_id = f"req_{uuid.uuid4().hex}"
    return JSONResponse(status_code=status, content={"error": {
        "code": code, "message": message, "request_id": request_id, "details": []}},
        headers={"X-Request-ID": request_id})


def admin_store():
    cfg = settings()
    if not cfg["database_url"]:
        return None
    try:
        return get_store(cfg["database_url"], cfg["key_pepper"])
    except (SQLAlchemyError, ValueError):
        return None


async def admin_identity(request: Request, store: Store):
    token = request.cookies.get("gateway_admin_session", "")
    try:
        identity = await run_in_threadpool(store.resolve_admin_session, token)
    except SQLAlchemyError:
        return None, admin_error(503, "gateway_unavailable", "Management session unavailable")
    if identity is None:
        return None, admin_error(401, "invalid_session", "Management login required")
    return identity, None


def public_identity(identity):
    return {"tenant_id": identity["tenant_id"], "account_id": identity["account_id"],
            "role": identity["role"], "csrf_token": identity["csrf_token"]}


@app.post("/admin/v1/session")
async def create_admin_session(request: Request):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return admin_error(400, "invalid_request", "Invalid JSON")
    if not isinstance(body, dict):
        return admin_error(400, "invalid_request", "Invalid login request")
    username, password = body.get("username"), body.get("password")
    if (not isinstance(username, str) or not isinstance(password, str)
            or len(username) > 200 or len(password) > 1024):
        return admin_error(400, "invalid_request", "Invalid login request")
    try:
        identity = await run_in_threadpool(store.login_admin, username, password)
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    if identity is None:
        return admin_error(401, "invalid_credentials", "Invalid login credentials")
    response = JSONResponse(public_identity(identity), headers={"Cache-Control": "no-store"})
    response.set_cookie("gateway_admin_session", identity["token"], max_age=28800,
                        path="/admin/v1", httponly=True, samesite="strict",
                        secure=settings()["admin_cookie_secure"] == "1")
    return response


@app.get("/admin/v1/session")
async def read_admin_session(request: Request):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    return error or public_identity(identity)


@app.delete("/admin/v1/session")
async def delete_admin_session(request: Request, x_csrf_token: str = Header(default="")):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    if not secrets.compare_digest(x_csrf_token, identity["csrf_token"]):
        return admin_error(403, "invalid_csrf", "Invalid CSRF token")
    try:
        await run_in_threadpool(store.logout_admin, request.cookies["gateway_admin_session"])
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    response = Response(status_code=204)
    response.delete_cookie("gateway_admin_session", path="/admin/v1")
    return response


@app.get("/admin/v1/usage/summary")
async def admin_usage_summary(request: Request, currency: str = "", account_id: str = ""):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    if not re.fullmatch(r"[A-Z]{3}", currency):
        return admin_error(400, "invalid_request", "Three-letter currency required")
    if account_id and account_id != identity["account_id"]:
        return admin_error(403, "forbidden", "Account is outside session scope")
    try:
        summary = await run_in_threadpool(billing_summary, store, identity["tenant_id"],
                                          identity["account_id"], currency)
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Billing store unavailable")
    return {key: summary[key] for key in ("currency", "confirmed_amount",
                                          "pending_attempt_count", "buckets")}


@app.get("/admin/v1/keys")
async def admin_keys(request: Request):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    try:
        keys = await run_in_threadpool(store.list_account_keys, identity["account_id"])
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Key store unavailable")
    return {"data": keys, "next_cursor": None}


@app.post("/admin/v1/keys")
async def admin_create_key(request: Request, x_csrf_token: str = Header(default=""),
                           idempotency_key: str = Header(default="")):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    if not secrets.compare_digest(x_csrf_token, identity["csrf_token"]):
        return admin_error(403, "invalid_csrf", "Invalid CSRF token")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return admin_error(400, "invalid_request", "Invalid JSON")
    if not isinstance(body, dict) or set(body) != {"name", "allowed_models"}:
        return admin_error(400, "invalid_request", "Invalid Key request")
    name, aliases = body["name"], body["allowed_models"]
    if (not isinstance(name, str) or not name or len(name) > 200 or
            not isinstance(aliases, list) or not aliases or len(aliases) > 100 or
            any(not isinstance(alias, str) or not alias for alias in aliases) or
            len(set(aliases)) != len(aliases)):
        return admin_error(400, "invalid_request", "Invalid Key request")
    try:
        created = await run_in_threadpool(store.create_account_key, identity["account_id"],
                                          name, aliases, idempotency_key)
    except PermissionError:
        return admin_error(403, "forbidden", "Model outside account authorization")
    except IdempotencyConflict:
        return admin_error(409, "idempotency_conflict", "Idempotency-Key reused with different request")
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid Key request")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Key store unavailable")
    created["account_id"] = identity["account_id"]
    return JSONResponse(status_code=200 if created["replayed"] else 201, content=created,
                        headers={"Cache-Control": "no-store"})


@app.get("/admin/v1/requests")
async def admin_requests(request: Request, limit: int = 20, cursor: str = ""):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    if not 1 <= limit <= 100:
        return admin_error(400, "invalid_request", "limit must be 1 to 100")
    try:
        ids, next_cursor = await run_in_threadpool(store.list_account_request_ids,
                                                   identity["tenant_id"], identity["account_id"],
                                                   limit, cursor or None)
        rows = [await run_in_threadpool(store.get_account_request, identity["tenant_id"],
                                        identity["account_id"], request_id) for request_id in ids]
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid request cursor")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Request store unavailable")
    return {"data": rows, "next_cursor": next_cursor}


@app.get("/admin/v1/requests/{request_id}")
async def admin_request_detail(request: Request, request_id: str):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    try:
        row = await run_in_threadpool(store.get_account_request, identity["tenant_id"],
                                      identity["account_id"], request_id)
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Request store unavailable")
    return row if row is not None else admin_error(404, "not_found", "Request not found")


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
            aliases = [alias for alias in aliases if await run_in_threadpool(store.resolve_route, alias)]
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Identity store unavailable")
    return {"object": "list", "data": [{"id": alias, "object": "model", "created": 0,
                                          "owned_by": "gateway"} for alias in aliases]}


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
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("model"), str):
        raise HTTPException(status_code=404, detail="Unknown model alias")
    alias = body["model"]
    if store is not None:
        await authorize(authorization, cfg, alias)
        try:
            route = await run_in_threadpool(store.resolve_route, alias)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Route store unavailable")
        if route is None:
            raise HTTPException(status_code=404, detail="Unknown model alias")
        upstream_key = os.getenv(route["credential_env"], "")
        upstream_url = route["url"]
        upstream_model = route["upstream_model"]
        extra_body = route["extra_body"]
    else:
        if alias != cfg["alias"]:
            raise HTTPException(status_code=404, detail="Unknown model alias")
        route = None
        upstream_key = cfg["upstream_key"]
        upstream_url = cfg["upstream_url"]
        upstream_model = cfg["upstream_model"]
        try:
            extra_body = json.loads(cfg["upstream_extra_body"])
        except ValueError:
            raise HTTPException(status_code=503, detail="Invalid upstream channel configuration")
    if not upstream_key:
        raise HTTPException(status_code=503, detail="Upstream credential is not configured")
    if not isinstance(body.get("messages"), list) or not body["messages"]:
        raise HTTPException(status_code=400, detail="messages must be a nonempty array")

    streamed = body.get("stream") is True
    upstream_body = dict(body)
    upstream_body["model"] = upstream_model
    if not isinstance(extra_body, dict) or set(extra_body) & {"model", "messages", "tools", "stream"}:
        raise HTTPException(status_code=503, detail="Invalid upstream channel configuration")
    upstream_body.update(extra_body)
    if store is None:
        request_id = f"req_{uuid.uuid4().hex}"
        attempt_id = f"att_{uuid.uuid4().hex}"
    else:
        try:
            request_id, attempt_id = await run_in_threadpool(
                store.start_attempt, identity, alias, upstream_model,
                cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
                cfg["billing_currency"] or None, cfg["price_schedule_mode"] == "1",
                None, route["route_id"], route["provider_type"])
        except BillingConfigurationError:
            raise HTTPException(status_code=503, detail="Billing configuration unavailable")
        except ValueError:
            raise HTTPException(status_code=401, detail="Key or model no longer available")
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Request store unavailable")
    tool_result_ids = [item["tool_call_id"] for item in body["messages"]
                       if isinstance(item, dict) and isinstance(item.get("tool_call_id"), str)]
    record = {"request_id": request_id, "attempt_id": attempt_id,
              "alias": alias, "upstream_model": upstream_model,
              "stream": streamed, "status": "started", "usage_status": "pending", "usage": None,
              "tool_call_ids": [], "tool_result_ids": tool_result_ids}
    events.append(record)

    async def persist():
        if store is not None:
            await run_in_threadpool(store.finish_attempt, request_id, attempt_id,
                                    record["status"], record["usage"])

    headers = {"Authorization": f"Bearer {upstream_key}", "Content-Type": "application/json"}
    client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15), trust_env=True)
    try:
        upstream = await client.send(client.build_request("POST", upstream_url,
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
        result["model"] = alias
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
