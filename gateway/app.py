"""Local Chat gateway with database-backed identity, billing, and account views."""

import asyncio
import json
import os
import re
import secrets
import uuid
from collections import deque
from contextlib import asynccontextmanager, suppress
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from gateway.store import (BillingConfigurationError, BudgetConfigurationError,
                           BudgetExceeded, BudgetSubjectUnavailable, IdempotencyConflict,
                           RevisionConflict, Store)
from gateway.billing import billing_summary
from gateway.budget import (get_budget_resource, list_budget_alerts, list_budget_resources,
                            set_budget_policy, valid_output_cap)
from gateway.errors import openai_budget_error
from gateway.recovery import recovery_loop, start_heartbeat, stop_heartbeat


@asynccontextmanager
async def lifespan(_app):
    cfg = settings()
    task = None
    if cfg["database_url"] and os.getenv("GATEWAY_RECOVERY_MODE", "1") != "0":
        store = get_store(cfg["database_url"], cfg["key_pepper"])
        task = asyncio.create_task(recovery_loop(store))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="LLM Gateway local service slice", lifespan=lifespan)
events = deque(maxlen=100)
ADMIN_WEB = Path(__file__).resolve().parent / "web"
ADMIN_HTML_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "connect-src 'self'; form-action 'self'; base-uri 'none'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


@app.get("/admin/", include_in_schema=False)
async def admin_console():
    return FileResponse(ADMIN_WEB / "admin.html", headers=ADMIN_HTML_HEADERS)


@app.get("/admin/assets/admin.css", include_in_schema=False)
async def admin_console_css():
    return FileResponse(ADMIN_WEB / "assets" / "admin.css", media_type="text/css",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/admin/assets/admin.js", include_in_schema=False)
async def admin_console_js():
    return FileResponse(ADMIN_WEB / "assets" / "admin.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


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
        "budget_mode": os.getenv("GATEWAY_BUDGET_MODE", "0"),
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
async def read_admin_session(request: Request, response: Response):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    response.headers["Cache-Control"] = "no-store"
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
async def admin_usage_summary(request: Request, response: Response,
                              currency: str = "", account_id: str = ""):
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
    response.headers["Cache-Control"] = "no-store"
    return {key: summary[key] for key in ("currency", "confirmed_amount",
                                          "pending_attempt_count", "buckets")}


async def admin_resource_list(request: Request, scope_type: str, limit: int,
                              cursor: str, account_id: str = ""):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    try:
        rows, next_cursor = await run_in_threadpool(
            list_budget_resources, store, scope_type, identity, limit, cursor or None,
            account_id or None)
    except PermissionError:
        return admin_error(403, "forbidden", "Management role required")
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid list limit or cursor")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    return JSONResponse(content=jsonable_encoder({"data": rows, "next_cursor": next_cursor}),
                        headers={"Cache-Control": "no-store"})


@app.get("/admin/v1/tenants")
async def admin_tenants(request: Request, limit: int = 20, cursor: str = ""):
    return await admin_resource_list(request, "tenant", limit, cursor)


@app.get("/admin/v1/accounts")
async def admin_accounts(request: Request, limit: int = 20, cursor: str = ""):
    return await admin_resource_list(request, "account", limit, cursor)


@app.get("/admin/v1/keys")
async def admin_keys(request: Request, limit: int = 20, cursor: str = "", account_id: str = ""):
    return await admin_resource_list(request, "key", limit, cursor, account_id)


@app.get("/admin/v1/budget-alerts")
async def admin_budget_alerts(request: Request, response: Response,
                              limit: int = 20, cursor: str = ""):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    try:
        rows, next_cursor = await run_in_threadpool(
            list_budget_alerts, store, identity, limit, cursor or None)
    except PermissionError:
        return admin_error(403, "forbidden", "Management role required")
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid alert limit or cursor")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Budget alert store unavailable")
    response.headers["Cache-Control"] = "no-store"
    return {"data": rows, "next_cursor": next_cursor}


async def admin_patch_budget(request: Request, scope_type: str, scope_id: str,
                             x_csrf_token: str):
    store = admin_store()
    if store is None:
        return admin_error(503, "gateway_unavailable", "Management store unavailable")
    identity, error = await admin_identity(request, store)
    if error is not None:
        return error
    if (identity["role"] not in ("tenant_admin", "platform_admin")
            or scope_type == "tenant" and identity["role"] != "platform_admin"):
        return admin_error(403, "forbidden", "Budget administrator role required")
    if not secrets.compare_digest(x_csrf_token, identity["csrf_token"]):
        return admin_error(403, "invalid_csrf", "Invalid CSRF token")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return admin_error(400, "invalid_request", "Invalid JSON")
    if (not isinstance(body, dict) or set(body) != {"revision", "budget"}
            or isinstance(body["revision"], bool) or not isinstance(body["revision"], int)
            or body["revision"] < 1 or not isinstance(body["budget"], dict)):
        return admin_error(400, "invalid_request", "revision and budget are required")
    budget = body["budget"]
    if (budget.get("mode") == "limited" and
            set(budget) == {"mode", "currency", "limit", "period", "timezone"}):
        fields = (budget["currency"], budget["limit"], budget["period"], budget["timezone"])
    elif budget == {"mode": "inherit"}:
        fields = (None, None, None, None)
    else:
        return admin_error(400, "invalid_request", "Invalid budget policy")
    try:
        await run_in_threadpool(set_budget_policy, store, scope_type, scope_id,
                                budget["mode"], *fields,
                                expected_revision=body["revision"], actor=identity)
        resource = await run_in_threadpool(get_budget_resource, store, scope_type,
                                           scope_id, identity)
    except RevisionConflict:
        return admin_error(409, "revision_conflict", "Resource revision changed")
    except PermissionError:
        return admin_error(404, "not_found", "Resource not found")
    except BudgetSubjectUnavailable:
        return admin_error(404, "not_found", "Resource not found")
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid budget policy")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Budget store unavailable")
    return resource if resource is not None else admin_error(404, "not_found", "Resource not found")


@app.patch("/admin/v1/tenants/{tenant_id}")
async def admin_patch_tenant(request: Request, tenant_id: str,
                             x_csrf_token: str = Header(default="")):
    return await admin_patch_budget(request, "tenant", tenant_id, x_csrf_token)


@app.patch("/admin/v1/accounts/{account_id}")
async def admin_patch_account(request: Request, account_id: str,
                              x_csrf_token: str = Header(default="")):
    return await admin_patch_budget(request, "account", account_id, x_csrf_token)


@app.patch("/admin/v1/keys/{key_id}")
async def admin_patch_key(request: Request, key_id: str,
                          x_csrf_token: str = Header(default="")):
    return await admin_patch_budget(request, "key", key_id, x_csrf_token)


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
async def admin_requests(request: Request, response: Response,
                         limit: int = 20, cursor: str = "",
                         key_id: str = ""):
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
                                                   limit, cursor or None, key_id or None)
        rows = [await run_in_threadpool(store.get_account_request, identity["tenant_id"],
                                        identity["account_id"], request_id) for request_id in ids]
    except ValueError:
        return admin_error(400, "invalid_request", "Invalid request cursor")
    except SQLAlchemyError:
        return admin_error(503, "gateway_unavailable", "Request store unavailable")
    response.headers["Cache-Control"] = "no-store"
    return {"data": rows, "next_cursor": next_cursor}


@app.get("/admin/v1/requests/{request_id}")
async def admin_request_detail(request: Request, response: Response, request_id: str):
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
    response.headers["Cache-Control"] = "no-store"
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
            aliases = [alias for alias in aliases if await run_in_threadpool(store.resolve_route, alias, None)]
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
            route = await run_in_threadpool(store.resolve_route, alias, None)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Route store unavailable")
        if route is None:
            raise HTTPException(status_code=404, detail="Unknown model alias")
        if route["protocol"] not in ("openai_chat", "anthropic_messages"):
            raise HTTPException(status_code=400, detail="Model does not support Chat input")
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
    if route is not None and route["protocol"] == "anthropic_messages":
        from gateway.bridge import proxy_chat_to_messages
        return await proxy_chat_to_messages(store, identity, cfg, route, alias, body)

    streamed = body.get("stream") is True
    upstream_body = dict(body)
    upstream_body["model"] = upstream_model
    if not isinstance(extra_body, dict) or set(extra_body) & {"model", "messages", "tools", "stream"}:
        raise HTTPException(status_code=503, detail="Invalid upstream channel configuration")
    upstream_body.update(extra_body)
    budget_enabled = store is not None and cfg["budget_mode"] != "0"
    output_cap = body.get("max_completion_tokens", body.get("max_tokens"))
    if budget_enabled and not valid_output_cap(output_cap):
        raise HTTPException(status_code=400, detail="A bounded output token limit is required")
    if store is None:
        request_id = f"req_{uuid.uuid4().hex}"
        attempt_id = f"att_{uuid.uuid4().hex}"
    else:
        try:
            request_id, attempt_id = await run_in_threadpool(
                store.start_attempt, identity, alias, upstream_model,
                cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
                cfg["billing_currency"] or None, cfg["price_schedule_mode"] == "1",
                None, route["route_id"], route["provider_type"],
                budget_enabled=budget_enabled, max_output_tokens=output_cap)
        except BudgetExceeded:
            return openai_budget_error()
        except BudgetConfigurationError:
            raise HTTPException(status_code=503, detail="Budget configuration unavailable")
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
    heartbeat = start_heartbeat(store, attempt_id) if store is not None else None

    async def persist():
        if store is not None:
            await stop_heartbeat(heartbeat)
            await run_in_threadpool(store.finish_attempt, request_id, attempt_id,
                                    record["status"], record["usage"])

    headers = {"Content-Type": "application/json"}
    if route is not None and route["auth_mode"] == "x-api-key":
        headers["x-api-key"] = upstream_key
    else:
        headers["Authorization"] = f"Bearer {upstream_key}"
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


def messages_error(status: int, error_type: str, message: str, code: str = "") -> JSONResponse:
    headers = {"X-Request-ID": f"req_{uuid.uuid4().hex}"}
    if code:
        headers["X-Gateway-Error-Code"] = code
    return JSONResponse(status_code=status, content={
        "type": "error", "error": {"type": error_type, "message": message}},
        headers=headers)


@app.post("/v1/responses")
async def responses(request: Request, authorization: str = Header(default="")):
    cfg = settings()
    store, identity = await authorize(authorization, cfg)
    if store is None:
        raise HTTPException(status_code=503, detail="Responses route is not configured")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("model"), str) or not body["model"]:
        raise HTTPException(status_code=400, detail="model is required")
    alias = body["model"]
    await authorize(authorization, cfg, alias)
    try:
        route = await run_in_threadpool(store.resolve_route, alias, "openai_responses")
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Route store unavailable")
    if route is None:
        raise HTTPException(status_code=404, detail="Unknown Responses model alias")
    from gateway.responses import proxy_responses
    return await proxy_responses(store, identity, cfg, route, alias, body)


@app.post("/v1/messages")
async def messages(request: Request, authorization: str = Header(default=""),
                   x_api_key: str = Header(default="", alias="x-api-key"),
                   anthropic_version: str = Header(default="", alias="anthropic-version")):
    if authorization and x_api_key:
        return messages_error(400, "invalid_request_error", "Use one gateway credential header")
    cfg = settings()
    if not cfg["database_url"]:
        return messages_error(503, "api_error", "Messages route is not configured")
    credential = authorization or (f"Bearer {x_api_key}" if x_api_key else "")
    try:
        store, identity = await authorize(credential, cfg)
    except HTTPException as exc:
        return messages_error(exc.status_code,
                              "api_error" if exc.status_code >= 500 else "authentication_error",
                              "Identity store unavailable" if exc.status_code >= 500
                              else "Invalid gateway credential")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return messages_error(400, "invalid_request_error", "Invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("model"), str) or not body["model"]:
        return messages_error(400, "invalid_request_error", "model is required")
    alias = body["model"]
    try:
        _, _ = await authorize(credential, cfg, alias)
        route = await run_in_threadpool(store.resolve_route, alias, "anthropic_messages")
    except HTTPException as exc:
        return messages_error(exc.status_code, "permission_error", "Model not allowed")
    except SQLAlchemyError:
        return messages_error(503, "api_error", "Route store unavailable")
    if route is None:
        return messages_error(404, "not_found_error", "Unknown Messages model alias")
    if (not isinstance(body.get("messages"), list) or not body["messages"]
            or any(not isinstance(item, dict) or item.get("role") not in ("user", "assistant")
                   or not isinstance(item.get("content"), (str, list))
                   for item in body["messages"])):
        return messages_error(400, "invalid_request_error", "messages must contain user or assistant content")
    max_tokens = body.get("max_tokens")
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        return messages_error(400, "invalid_request_error", "max_tokens must be positive")
    if cfg["budget_mode"] != "0" and not valid_output_cap(max_tokens):
        return messages_error(400, "invalid_request_error", "max_tokens exceeds budget cap")
    if set(body) & {"tenant_id", "account_id", "route_id", "channel_id", "base_url", "credential"}:
        return messages_error(400, "invalid_request_error", "Reserved routing field")
    if anthropic_version and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", anthropic_version):
        return messages_error(400, "invalid_request_error", "Invalid anthropic-version")
    extra_body = route["extra_body"]
    if not isinstance(extra_body, dict) or set(extra_body) & set(body):
        return messages_error(503, "api_error", "Invalid channel configuration")
    upstream_key = os.getenv(route["credential_env"], "")
    if not upstream_key:
        return messages_error(503, "api_error", "Upstream credential is not configured")
    upstream_body = {**body, **extra_body, "model": route["upstream_model"]}
    try:
        request_id, attempt_id = await run_in_threadpool(
            store.start_attempt, identity, alias, route["upstream_model"],
            cfg["billing_price_version"] or None, cfg["provider_price_version"] or None,
            cfg["billing_currency"] or None, cfg["price_schedule_mode"] == "1",
            None, route["route_id"], route["provider_type"], "anthropic_messages",
            budget_enabled=cfg["budget_mode"] != "0", max_output_tokens=max_tokens)
    except BudgetExceeded:
        return messages_error(429, "rate_limit_error", "Budget exceeded", "budget_exceeded")
    except BudgetConfigurationError:
        return messages_error(503, "api_error", "Budget configuration unavailable")
    except BillingConfigurationError:
        return messages_error(503, "api_error", "Billing configuration unavailable")
    except ValueError:
        return messages_error(401, "authentication_error", "Key or route no longer available")
    except SQLAlchemyError:
        return messages_error(503, "api_error", "Request store unavailable")
    result_headers = {"X-Request-ID": request_id}
    record = {"request_id": request_id, "attempt_id": attempt_id, "alias": alias,
              "upstream_model": route["upstream_model"], "stream": body.get("stream") is True,
              "status": "started", "usage": None, "usage_status": "pending"}
    events.append(record)
    heartbeat = start_heartbeat(store, attempt_id)

    async def persist():
        await stop_heartbeat(heartbeat)
        await run_in_threadpool(store.finish_attempt, request_id, attempt_id,
                                record["status"], record["usage"])

    headers = {"Content-Type": "application/json",
               "anthropic-version": anthropic_version or "2023-06-01"}
    if route["auth_mode"] == "x-api-key":
        headers["x-api-key"] = upstream_key
    else:
        headers["Authorization"] = f"Bearer {upstream_key}"
    client = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15), trust_env=True)
    try:
        upstream = await client.send(client.build_request(
            "POST", route["url"], headers=headers, json=upstream_body), stream=True)
    except httpx.HTTPError:
        record["status"] = "upstream_connection_error"
        await client.aclose()
        await persist()
        return JSONResponse(status_code=502, content={"type": "error", "error": {
            "type": "api_error", "message": "Upstream connection failed"}}, headers=result_headers)
    if upstream.status_code >= 400:
        record["status"] = f"upstream_http_{upstream.status_code}"
        await upstream.aclose()
        await client.aclose()
        await persist()
        return JSONResponse(status_code=upstream.status_code, content={"type": "error", "error": {
            "type": "api_error", "message": "Upstream rejected request"}}, headers=result_headers)

    if body.get("stream") is True:
        async def chunks():
            pending = b""
            initial_usage = {}
            final_usage = None
            started = stopped = failed = False
            try:
                async for chunk in upstream.aiter_bytes():
                    pending = (pending + chunk).replace(b"\r\n", b"\n")
                    if len(pending) > 1024 * 1024:
                        raise ValueError("Oversized SSE frame")
                    while b"\n\n" in pending:
                        frame, pending = pending.split(b"\n\n", 1)
                        data_lines = [line[5:].lstrip() for line in frame.split(b"\n")
                                      if line.startswith(b"data:")]
                        if data_lines:
                            try:
                                event = json.loads(b"\n".join(data_lines))
                            except ValueError:
                                event = None
                            if isinstance(event, dict):
                                kind = event.get("type")
                                if kind == "message_start" and isinstance(event.get("message"), dict):
                                    started = True
                                    initial_usage = event["message"].get("usage") or {}
                                    event["message"]["model"] = alias
                                    frame = b"\n".join(line for line in frame.split(b"\n")
                                                       if not line.startswith(b"data:"))
                                    frame += b"\ndata: " + json.dumps(event, separators=(",", ":")).encode()
                                elif kind == "message_delta" and isinstance(event.get("usage"), dict):
                                    final_usage = event["usage"]
                                elif kind == "message_stop":
                                    stopped = True
                                elif kind == "error" or "error" in event:
                                    failed = True
                        yield frame + b"\n\n"
                if started and stopped and not failed:
                    if final_usage is not None:
                        record["usage"] = {**initial_usage, **final_usage}
                        record["usage_status"] = "confirmed"
                    record["status"] = "completed"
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

        return StreamingResponse(chunks(), media_type="text/event-stream", headers=result_headers)

    try:
        payload = await upstream.aread()
        result = json.loads(payload)
        if (not isinstance(result, dict) or result.get("type") != "message"
                or not isinstance(result.get("content"), list)):
            raise ValueError("Unexpected Messages response")
        record["usage"] = result.get("usage")
        record["usage_status"] = "confirmed" if record["usage"] is not None else "pending"
        record["status"] = "completed"
        result["model"] = alias
        return JSONResponse(content=result, headers=result_headers)
    except (ValueError, httpx.HTTPError):
        record["status"] = "invalid_upstream_response"
        return JSONResponse(status_code=502, content={"type": "error", "error": {
            "type": "api_error", "message": "Invalid upstream response"}}, headers=result_headers)
    finally:
        await upstream.aclose()
        await client.aclose()
        await persist()
