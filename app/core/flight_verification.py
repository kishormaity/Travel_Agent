"""Extra restrictions for operator-enabled, single-search flight verification."""
import asyncio
import json
import logging
import os
import re
import time
from threading import Event, Lock

import httpx

from app.core import operations as ops
from app.core.provider_limits import stop, usage


MODE = os.getenv("WAYFARER_FLIGHT_VERIFICATION", "")
if MODE not in ("", "fli", "fli+octotrip"):
    raise ValueError("Invalid flight verification policy")

_gate = Lock()
# A denial can arrive during startup discovery, outside any plan context.
denied = Event()
throttled = Event()
_next_message = 0.0


def record_attempts(outcome, attempts):
    identity = ops.request.get()
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", identity):
        identity = "unknown"
    ops.record("fli_" + outcome, attempts)
    logging.getLogger("wayfarer.diagnostics").warning(
        "request_id=%s stage=fli upstream_attempts=%s outcome=%s",
        identity, attempts if attempts is not None else "unknown", outcome,
    )


def record_result(payload):
    attempts = payload.get("upstream_attempts") if isinstance(payload, dict) else None
    if type(attempts) is not int or attempts not in (0, 1):
        record_attempts("missing_accounting", None)
        stop()
    status = payload.get("http_status")
    if status == 429:
        throttled.set()
        outcome = "quota"
    elif status in (401, 403):
        denied.set()
        outcome = "access_denied"
    elif isinstance(status, int) and 300 <= status < 400:
        outcome = "redirect_blocked"
    elif payload.get("error_type") == "timeout":
        outcome = "timeout"
    elif payload.get("success") is True and isinstance(payload.get("flights"), list):
        outcome = "found" if payload["flights"] else "empty"
    else:
        outcome = "provider_failure"
    record_attempts(outcome, attempts)


def reserve_search(provider, canonical, arguments):
    """Share one permit per provider across graph tasks, retries and replans."""
    if not MODE or provider not in ("fli", "octotrip"):
        return
    plan = usage.get()
    permitted = (
        provider == "fli" and canonical in ("search_flights", "fli_search_flights")
        or provider == "octotrip" and MODE == "fli+octotrip"
        and canonical in ("octotrip_search", "flight_octotrip_search")
    )
    with _gate:
        if (not permitted or plan is None or arguments.get("return_date")
                or provider in plan.get("flight_searches", set())):
            ops.record("flight_budget_exhausted")
            if provider == "fli":
                record_attempts("budget_exhausted", 0)
            stop()
        plan.setdefault("flight_searches", set()).add(provider)


def _hooks(provider):
    # Guard even transport-level replays. A fresh MCP session starts with
    # initialize, so a stale local child cannot receive tools/call.
    verified = False
    messages = 0

    async def before(request):
        nonlocal messages
        ops.remaining()
        if throttled.is_set():
            stop()
        if denied.is_set():
            raise PermissionError("Flight verification access denied")
        plan = usage.get()
        if provider == "octotrip":
            with _gate:
                # At most one discovery and one tool session worth of traffic.
                if (MODE != "fli+octotrip" or messages >= 5
                        or (plan is not None and plan.get("octotrip_http", 0) >= 10)):
                    stop()
                messages += 1
                if plan is not None:
                    plan["octotrip_http"] = plan.get("octotrip_http", 0) + 1
            await _pace()
            if throttled.is_set():
                stop()
            if denied.is_set():
                raise PermissionError("Flight verification access denied")
        if request.method != "POST":
            return
        event = ops.quota_event.get()
        if event is not None and event.is_set():
            stop()
        message = json.loads(request.content)
        if message.get("method") != "tools/call":
            return
        with _gate:
            if ((provider == "fli" and not verified) or plan is None
                    or provider not in plan.get("flight_searches", ())
                    or provider in plan.get("flight_dispatched", ())):
                stop()
            plan.setdefault("flight_dispatched", set()).add(provider)

    async def after(response):
        nonlocal verified
        if response.status_code in (401, 403):
            denied.set()
            ops.record("flight_access_denied")
            response.raise_for_status()
        if response.is_redirect:
            raise httpx.HTTPStatusError("MCP redirect blocked", request=response.request, response=response)
        if provider == "fli" and response.headers.get("x-wayfarer-single-fetch") == "1":
            verified = True
        if response.status_code == 429:
            throttled.set()
            stop()

    return {"request": [before], "response": [after]}


def local_client(**kwargs):
    # Parent and loopback child share the host monotonic clock.
    from app.core.config import settings
    headers = dict(kwargs.pop("headers", None) or {})
    headers["X-Wayfarer-Deadline"] = str(time.monotonic() + ops.remaining(settings.remote_mcp_timeout))
    return httpx.AsyncClient(**kwargs, headers=headers, trust_env=False, follow_redirects=False,
                             event_hooks=_hooks("fli"))


async def _pace():
    global _next_message
    while True:
        with _gate:
            now = time.monotonic()
            delay = _next_message - now
            if delay <= 0:
                ops.remaining()
                _next_message = now + 1.1
                return
        await asyncio.sleep(ops.remaining(delay))


def fallback_client(**kwargs):
    return httpx.AsyncClient(**kwargs, follow_redirects=False, event_hooks=_hooks("octotrip"))
