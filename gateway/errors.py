"""Shared public inference errors for gateway-side admission failures."""

import uuid

from fastapi.responses import JSONResponse


def openai_budget_error():
    request_id = f"req_{uuid.uuid4().hex}"
    return JSONResponse(status_code=429, content={"error": {
        "message": "Budget exceeded", "type": "rate_limit_error",
        "param": None, "code": "budget_exceeded"}}, headers={
            "X-Request-ID": request_id, "X-Gateway-Error-Code": "budget_exceeded"})
