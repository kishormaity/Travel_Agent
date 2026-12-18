"""Provider limits per process and per orchestration. All charges precede dispatch."""
import json
import os
import time
from collections import deque
from contextvars import ContextVar
from threading import Lock

from app.core import operations as ops

usage = ContextVar("provider_usage", default=None)


def stop():
    event = ops.quota_event.get()
    if event is not None:
        event.set()
    raise ops.QuotaExceeded("Provider allowance exhausted")


def check_response(response):
    if response.status_code == 429 and usage.get() is not None:
        stop()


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
            stop()
        counters = usage.get()
        event = ops.quota_event.get()
        if event and event.is_set():
            stop()
        rule = self.config.get(provider)
        if rule is None and (self.production or (counters is not None and provider in {"hasdata","apify"})):
            stop()
        if not rule:
            rule = {"rpm":300,"cost":1,"credits":1000000}
        with self.lock:
            now = time.monotonic()
            window = self.calls.setdefault(provider,deque())
            while window and window[0]<=now-60:
                window.popleft()
            cost = max(rule["cost"],10 if provider=="hasdata" else 1)*units
            total = self.spent.get(provider,0)+cost
            if (len(window)>=min(rule["rpm"],10 if provider=="groq" and (self.production or counters is not None) else 1000000) or total>rule["credits"]
                    or (provider=="geoapify" and len(window)>=5 and window[-5]>now-1)
                    or (counters is not None and counters["calls"]>=self.maximum)):
                stop()
            window.append(now)
            self.spent[provider] = total
            if counters is not None:
                counters["calls"] += 1


limits = Limits()
