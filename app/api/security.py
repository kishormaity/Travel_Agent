from app.core import operations as ops
"""Public HTTP policy for the single-process demo."""
import asyncio
import os
import re
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders

from app.services.orchestration import Rejected
from app.database.engine import Unavailable


router = APIRouter()
MESSAGES = {
    400: ("bad_request", "Invalid request."),
    401: ("invalid_session", "A valid session is required."),
    404: ("not_found", "Resource not found."),
    405: ("method_not_allowed", "Method not allowed."),
    409: ("busy", "Conversation in use."),
    413: ("too_large", "Request too large."),
    422: ("invalid_input", "Check the request fields."),
    429: ("rate_limit", "Request limit reached."),
    500: ("internal_error", "Request failed."),
    502: ("no_result", "No itinerary available."),
    504: ("timeout", "Execution deadline exceeded."),
    503: ("capacity", "Service at capacity."),
}


def failure(status, request_id, reason=None):
    code, message = MESSAGES.get(status, MESSAGES[500])
    if status == 429 and reason in {"provider_configuration", "provider_credits", "provider_rate_limit", "local_limit"}:
        return {"code": code, "message": message, "request_id": request_id, "reason": reason,
                "retryable": reason in {"provider_rate_limit", "local_limit"}}
    return {"code": code, "message": message, "request_id": request_id,
            "retryable": status in {409, 429, 502, 503, 504}}


def error_response(status, request_id, reason=None):
    return JSONResponse(failure(status, request_id, reason), status_code=status,
                        headers={"WWW-Authenticate": "Bearer"} if status == 401 else {})


def allowed_origins():
    dev = os.getenv("WAYFARER_ENV", "development") == "development"
    default = "http://localhost:3000,http://127.0.0.1:3000" if dev else ""
    origins = [s.strip() for s in os.getenv("WAYFARER_ORIGINS", default).split(",") if s.strip()]
    for origin in origins:
        if not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(:[0-9]{1,5})?", origin) or (
            not dev and not origin.startswith("https://")
        ):
            raise ValueError("Invalid WAYFARER_ORIGINS")
    return origins


class Boundary:
    """Bound HTTP bodies, including chunked requests, and normalize errors."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        import time
        start = time.monotonic()
        request_id = str(uuid4())
        token = ops.request.set(request_id)
        graph = scope["method"]=="POST" and scope["path"].rstrip("/").endswith(("/chat","/chat/stream","/trips"))
        end = start + scope["app"].state.service.seconds if graph else None
        budget = ops.deadline.set(end)
        try:
            await self.handle(scope,receive,send,request_id)
        finally:
            ops.record("http_seconds",time.monotonic()-start)
            ops.deadline.reset(budget)
            ops.request.reset(token)

    async def handle(self,scope,receive,send,request_id):
        scope.setdefault("state", {})["request_id"] = request_id
        started = False

        async def respond(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                # Once streaming starts, the SSE terminal handler owns this same deadline.
                if timer and not timer.expired():
                    timer.reschedule(None)
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        async def limited_receive():
            nonlocal remaining
            event = await receive()
            remaining -= len(event.get("body", b""))
            if remaining < 0:
                from starlette.exceptions import HTTPException
                raise HTTPException(413)
            return event

        timer = None
        remaining = 32768
        reason = None
        try:
            headers = Headers(scope=scope)
            size = headers.get("content-length", "0")
            if not size.isdecimal() or len(size) > 10 or int(size) > remaining:
                raise Rejected(413)
            async with asyncio.timeout(ops.remaining() if ops.deadline.get() else None) as timer:
                await self.app(scope, limited_receive, respond)
            return
        except TimeoutError as exc:
            ops.diagnose("http_timeout", exc)
            status = 504
        except Unavailable as exc:
            ops.diagnose("database", exc)
            status = 503
        except ops.QuotaExceeded as exc:
            ops.diagnose("quota", exc)
            status = 429
        except Rejected as exc:
            status = exc.status
            reason = exc.reason
            ops.record("rejection",status)
        except Exception as exc:
            ops.diagnose("http_stream" if started else "http_dispatch", exc)
            status = 500
        timer = None
        if not started:
            await error_response(status, request_id, reason)(scope, receive, respond)


def visitor(request: Request):
    values = request.headers.getlist("authorization")
    if len(values) != 1:
        raise Rejected(401)
    return request.app.state.service.authenticate(values[0])


@router.post("/session")
def issue(request: Request):
    return request.app.state.service.issue()


@router.delete("/session")
def revoke(request: Request):
    request.app.state.service.revoke(visitor(request))
    return {"status": "revoked"}
