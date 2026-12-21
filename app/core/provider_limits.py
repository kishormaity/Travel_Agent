"""Provider limits per process and per orchestration. All charges precede dispatch."""
import json
import logging
import os
import time
from collections import deque
from contextvars import ContextVar
from threading import Lock

from app.core import operations as ops

usage = ContextVar("provider_usage", default=None)
TRAVEL = frozenset({"fli", "octotrip", "geoapify", "apify", "openmeteo", "weatherapi",
                    "currency", "hasdata", "maqami", "ticketlens", "obo"})


def plan_budget(goal):
    from app.services.scope import scope
    from app.core.flight_verification import MODE
    optional = TRAVEL if scope(goal) == "complete" else frozenset()
    if MODE:
        optional = optional.difference({"fli", "octotrip"})
    return {"calls": 0, "optional": optional, "blocked": {}}


def category(reason):
    if reason in ("missing_rule", "missing_key"):
        return "provider_configuration"
    if reason == "upstream_429":
        return "provider_rate_limit"
    if "credits" in reason.split("+"):
        return "provider_credits"
    return "local_limit"


def record_denial(reason, provider):
    counters = usage.get()
    event = ops.quota_event.get()
    local = (counters is not None and provider in counters.get("optional", ())
             and set(reason.split("+")) <= {"missing_rule", "missing_key", "upstream_429", "credits", "rpm", "burst"})
    if local:
        # The same mutable budget is shared by graph workers and the MCP event loop.
        counters["blocked"].setdefault(provider, category(reason))
    else:
        if counters is not None and reason != "shared_stop":
            counters.setdefault("fatal", category(reason))
        if event is not None:
            event.set()
    if identity := ops.diagnostic_id():
        label = provider if provider in TRAVEL or provider in {"groq", "openai", "google_genai"} else "other"
        logging.getLogger("wayfarer.diagnostics").warning(
            "request_id=%s stage=quota provider=%s reason=%s", identity, label, reason)


def stop(reason="shared_stop", provider=None):
    record_denial(reason, provider)
    raise ops.QuotaExceeded("Provider allowance exhausted")


def check_response(response, provider=None):
    if response.status_code == 429 and usage.get() is not None:
        stop("upstream_429", provider)


class Limits:
    def __init__(self):
        self.lock = Lock()
        self.calls = {}
        self.spent = {}
        self.production = os.getenv("WAYFARER_ENV","development") != "development"
        self.config = json.loads(os.getenv("WAYFARER_PROVIDER_LIMITS","{}"))
        self.maximum = int(os.getenv("WAYFARER_PLAN_CALLS","30"))
        if not 1 <= self.maximum <= 100 or not isinstance(self.config,dict):
            raise ValueError("Invalid provider policy")
        for rule in self.config.values():
            if (not isinstance(rule,dict) or set(rule) != {"rpm","credits","cost"} or
                    any(type(n)!=int or not 1<=n<=1000000 for n in rule.values())):
                raise ValueError("Invalid provider allowance")

    def reserve(self, provider, units=1):
        ops.remaining()
        if type(units) is not int or units<=0:
            stop("invalid_units", provider)
        counters = usage.get()
        event = ops.quota_event.get()
        if event and event.is_set():
            stop("shared_stop", provider)
        with self.lock:
            # A parallel task can exhaust the plan while this caller waits.
            if event and event.is_set():
                stop("shared_stop", provider)
            if counters is not None and provider in counters.get("blocked", {}):
                raise ops.QuotaExceeded("Provider unavailable for this plan")
            rule = self.config.get(provider)
            if rule is None and (self.production or (counters is not None and provider in {"hasdata","apify"})):
                stop("missing_rule", provider)
            if not rule:
                rule = {"rpm":300,"cost":1,"credits":1000000}
            if self.production and provider in {"geoapify", "weatherapi"}:
                from app.core.config import settings
                key = settings.geoapify_api_key if provider == "geoapify" else settings.weather_api_key
                if not key or not key.strip():
                    stop("missing_key", provider)
            now = time.monotonic()
            window = self.calls.setdefault(provider,deque())
            while window and window[0]<=now-60:
                window.popleft()
            cost = max(rule["cost"],10 if provider=="hasdata" else 1)*units
            total = self.spent.get(provider,0)+cost
            rpm = min(rule["rpm"], 10) if provider=="groq" and (self.production or counters is not None) else rule["rpm"]
            denied = []
            if len(window) >= rpm:
                denied.append("rpm")
            if total > rule["credits"]:
                denied.append("credits")
            if provider=="geoapify" and len(window)>=5 and window[-5]>now-1:
                denied.append("burst")
            if counters is not None and counters["calls"]>=self.maximum:
                denied.append("plan")
            if denied:
                stop("+".join(denied), provider)
            window.append(now)
            self.spent[provider] = total
            if counters is not None:
                counters["calls"] += 1


limits = Limits()
