"""Monotonic execution budget and bounded, process-local numerical evidence."""
import asyncio
import logging
import re
import time
from collections import Counter, deque
from contextvars import ContextVar
from threading import Event, Lock
import os



deadline = ContextVar("deadline", default=None)
request = ContextVar("operation", default=None)
_lock = Lock()
counts = Counter()
samples = deque(maxlen=2048)


def record(event, value=None):
    with _lock:
        counts[event] += 1
        samples.append((request.get(), event, value))


def remaining(cap=120.0):
    end = deadline.get()
    left = cap if end is None else min(cap, end-time.monotonic())
    if left <= 0:
        raise TimeoutError("Execution deadline exceeded")
    return left


def pause(delay):
    left = remaining()
    time.sleep(min(delay,left))
    if delay >= left:
        raise TimeoutError("Retry exceeds deadline")
    remaining()


async def await_job(job):
    from app.services.orchestration import Rejected
    # Shield the worker. Only its own finally block releases the reservation.
    future = asyncio.wrap_future(job)
    future.add_done_callback(lambda f: None if f.cancelled() else f.exception())
    try:
        return await asyncio.wait_for(asyncio.shield(future),max(0,job.expires-time.monotonic()))
    except TimeoutError:
        record("client_timeout")
        raise Rejected(504) from None


def diagnostic_id():
    identity = request.get()
    if isinstance(identity, str) and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", identity):
        return identity


def diagnose(stage: str, error: Exception, *, reason=None):
    """Log only internal labels and code locations, never exception text or locals."""
    identity = diagnostic_id()
    if not identity:
        return
    source = "unknown"
    tb = error.__traceback__
    while tb:
        module = tb.tb_frame.f_globals.get("__name__", "")
        if re.fullmatch(r"app(?:\.[a-zA-Z0-9_]+)+", module):
            source = f"{module}:{tb.tb_lineno}"
        tb = tb.tb_next
    name = type(error).__name__
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
        name = "Exception"
    reasons = {"invalid_cabin", "invalid_preferences", "invalid_json", "invalid_schema",
               "missing_flight_date", "unknown_airport", "invalid_arguments", "scope_mismatch",
               "invalid_dependency", "repeated_invalid_plan", "missing_flight_task", "invalid_plan"}
    suffix = " reason=" + reason if reason in reasons else ""
    logging.getLogger("wayfarer.diagnostics").warning(
        "request_id=%s stage=%s exception=%s source=%s%s", identity, stage, name, source, suffix,
    )


class ModelFailure(Exception):
    """Sanitized terminal provider failure for a managed request."""
    def __init__(self, status):
        self.status = status
        super().__init__()


class QuotaExceeded(Exception):
    pass


quota_event = ContextVar("quota_event", default=None)


class AttemptWindows:
    def __init__(self):
        self.lock = Lock()
        self.windows = {"model": deque(), "travel": deque()}
        production = os.getenv("WAYFARER_ENV","development") != "development"
        self.limits = {}
        for category, default in (("model",30), ("travel",90)):
            key = f"WAYFARER_{category.upper()}_ATTEMPTS_PER_MINUTE"
            limit = int(os.getenv(key, default if production else 0))
            if not 0 <= limit <= 100000 or (production and not limit):
                raise ValueError(f"Invalid {key}")
            self.limits[category] = limit

    def charge(self, category):
        remaining()
        event = quota_event.get()
        if event and event.is_set():
            raise QuotaExceeded()
        limit = self.limits[category]
        if not limit:
            return
        with self.lock:
            now = time.monotonic()
            window = self.windows[category]
            while window and window[0] <= now-60:
                window.popleft()
            if len(window) >= limit:
                if event:
                    event.set()
                record("quota_"+category)
                if identity := diagnostic_id():
                    logging.getLogger("wayfarer.diagnostics").warning(
                        "request_id=%s stage=quota reason=global_%s_rpm", identity, category)
                raise QuotaExceeded()
            window.append(now)


attempts = AttemptWindows()


def travel_attempt(provider, units=1):
    from app.core.config import settings
    if not settings.provider_enabled(provider):
        raise ValueError("Provider disabled")
    from app.core.provider_limits import limits
    limits.reserve(provider, units)
    attempts.charge("travel")
