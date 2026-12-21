from app.core import operations as ops
"""Durable anonymous sessions and synchronous graph admission."""
import hmac
import os
import json
import re
import secrets
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import RLock
from uuid import uuid4

from app.database import store
from app.database.engine import connect, transaction
from app.core.config import settings


_PRIVATE_KEYS = {
    "apikey", "accesstoken", "token", "authorization", "headers", "password", "secret",
    "requestheaders", "request", "rawdata", "providerpayload", "rawproviderpayload", "debug",
    "cookie", "raw", "rawresponse", "rawmetadata", "rawpayload", "providerurl", "error", "traceback",
}
_CREDENTIAL = re.compile(
    r"(?i)(?:https?://[^\s]*[?&](?:api[_-]?key|key|token|access_token|signature)=[^\s]+"
    r"|bearer\s+[^\s]+|v1\.[a-f0-9]{48}\.\d+\.\d+\.[a-f0-9]{64})"
)


def public_data(value, secrets_to_hide):
    """Remove provider-only fields before both trip storage and SSE serialization."""
    if isinstance(value, dict):
        return {k: public_data(v, secrets_to_hide) for k, v in value.items()
                if re.sub("[^a-z]", "", str(k).lower()) not in _PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [public_data(item, secrets_to_hide) for item in value]
    if isinstance(value, str):
        for secret in secrets_to_hide:
            value = value.replace(secret, "[redacted]")
        return _CREDENTIAL.sub("[redacted]", value)
    return value


def has_travel_results(data):
    """A provider label or a generated itinerary alone is not a usable partial result."""
    if any(row.get("origin") and row.get("destination") and
           (row.get("airline") or row.get("flight_number") or row.get("departure_time"))
           for row in data.get("flights", [])):
        return True
    if any(row.get("name") or row.get("property_name")
           for section in ("hotels", "attractions") for row in data.get(section, [])):
        return True
    if any(row.get("origin") and row.get("destination") and
           (row.get("distance_km") is not None or row.get("duration_minutes") is not None)
           for row in data.get("routes", [])):
        return True
    for weather in data.get("weather", []):
        if weather.get("data_type") == "unavailable":
            continue
        for row in (weather, *(weather.get("daily_forecast") or [])):
            if not isinstance(row, dict) or row.get("data_type") == "unavailable":
                continue
            if row.get("condition") or any(type(row.get(field)) in (int, float) for field in
                                          ("temperature_c", "temp_min_c", "temp_max_c", "precipitation_probability")):
                return True
    return False


class Rejected(Exception):
    def __init__(self, status: int, reason=None):
        self.status = status
        self.reason = reason


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: str(uuid4()))
    busy: bool = False


@dataclass
class Visitor:
    owner: str
    expires: int
    conversations: dict[str, Conversation] = field(default_factory=dict)
    requests: deque = field(default_factory=deque)
    revoked: bool = False


def limit(name, default, ceiling):
    value = int(os.getenv("WAYFARER_" + name, default))
    if not 1 <= value <= ceiling:
        raise ValueError(f"Invalid {name} limit")
    return value


class Orchestrator:
    def __init__(self, coordinator, clock=time.time):
        self.coordinator = coordinator
        self.clock = clock
        secret = os.getenv("WAYFARER_SESSION_SECRET")
        if secret is None and os.getenv("WAYFARER_ENV", "development") == "development":
            self.key = secrets.token_bytes(32)
        elif secret and len(secret.encode()) >= 32:
            self.key = secret.encode()
        else:
            raise ValueError("Configure WAYFARER_SESSION_SECRET with at least 32 random bytes")
        self.ttl = limit("SESSION_TTL", 3600, 86400)
        self.rate = limit("REQUESTS_PER_MINUTE", 30, 600)
        self.seconds = limit("EXECUTION_SECONDS",90,300)
        self.capacity = limit("MAX_EXECUTIONS", 4, 32)
        self.max_sessions = limit("MAX_SESSIONS", 256, 4096)
        self.max_conversations = limit("MAX_CONVERSATIONS", 8, 32)
        self.issue_rate = limit("SESSIONS_PER_MINUTE", 30, 600)
        self.issued = deque()
        self.sessions: dict[str, Visitor] = {}
        self.lock = RLock()
        self.active = 0
        self.closed = False
        self.engine = connect()
        self.pool = ThreadPoolExecutor(max_workers=self.capacity, thread_name_prefix="travel")

    def _signature(self, payload):
        return hmac.digest(self.key, payload.encode("ascii"), "sha256").hex()

    def _prune(self, now):
        for owner, session in list(self.sessions.items()):
            if (session.revoked or session.expires <= now) and not any(
                c.busy for c in session.conversations.values()
            ):
                del self.sessions[owner]

    def issue(self):
        with self.lock:
            now = int(self.clock())
            self._prune(now)
            if self.closed or len(self.sessions) >= self.max_sessions:
                raise Rejected(503)
            while self.issued and self.issued[0] <= now - 60:
                self.issued.popleft()
            if len(self.issued) >= self.issue_rate:
                raise Rejected(429)
            self.issued.append(now)
            owner = secrets.token_hex(24)
            exp = now + self.ttl
            if not store.create_session(self.engine, owner, now, exp, self.max_sessions, self._busy()):
                raise Rejected(503)
            self.sessions[owner] = Visitor(owner, exp)
            payload = f"v1.{owner}.{now}.{exp}"
            return {"token": payload + "." + self._signature(payload), "expires_at": exp}

    def authenticate(self, header):
        if len(header) > 160 or not re.fullmatch(
            r"Bearer v1\.[a-f0-9]{48}\.[1-9][0-9]{0,10}\.[1-9][0-9]{0,10}\.[a-f0-9]{64}", header
        ):
            raise Rejected(401)
        payload, signature = header[7:].rsplit(".", 1)
        if not hmac.compare_digest(self._signature(payload), signature):
            raise Rejected(401)
        _, owner, issued, expires = payload.split(".")
        with self.lock:
            now = self.clock()
            self._prune(now)
            if self.closed or not int(issued) <= now < int(expires) or int(expires)-int(issued) != self.ttl:
                raise Rejected(401)
            with transaction(self.engine) as conn:
                expiry = store.owned(conn, owner, now)
                if not expiry or expiry.timestamp() != int(expires):
                    raise Rejected(401)
                if owner not in self.sessions:
                    visitor = Visitor(owner, int(expires))
                    for row in store.run(conn, """SELECT id FROM conversations WHERE owner=:owner
                                                 ORDER BY updated_at,id""", owner=owner):
                        visitor.conversations[str(row.id)] = Conversation(str(row.id))
                    self.sessions[owner] = visitor
            session = self.sessions[owner]
            while session.requests and session.requests[0] <= now - 60:
                session.requests.popleft()
            if len(session.requests) >= self.rate:
                raise Rejected(429)
            session.requests.append(now)
            return session

    def _busy(self):
        return [owner for owner, visitor in self.sessions.items()
                if any(c.busy for c in visitor.conversations.values())]

    def sweep(self):
        with self.lock, transaction(self.engine) as conn:
            self._prune(self.clock())
            store.cleanup(conn, self.clock(), self._busy())

    def _check(self, session):
        if (self.closed or self.sessions.get(session.owner) is not session
                or session.revoked or session.expires <= self.clock()):
            raise Rejected(401)

    def revoke(self, session):
        with self.lock:
            self._check(session)
            with transaction(self.engine) as conn:
                store.run(conn, "UPDATE sessions SET revoked_at=:now WHERE owner=:owner",
                          now=store.utc(self.clock()), owner=session.owner)
            session.revoked = True
            self._prune(self.clock())

    def trips(self, session, trip_id=None, limit=32, offset=0):
        with self.lock, transaction(self.engine) as conn:
            self._check(session)
            if not store.owned(conn, session.owner, self.clock()):
                raise Rejected(401)
            sql = store.LATEST
            if trip_id is not None:
                sql += "AND t.id=:tid "
            sql += "ORDER BY c.updated_at DESC, c.id LIMIT :limit OFFSET :offset"
            rows = store.run(conn, sql, owner=session.owner, tid=trip_id, limit=limit, offset=offset)
            if trip_id is not None:
                return [row.snapshot for row in rows]
            fields = ("trip_id", "conversation_id", "destination", "days", "travelers", "budget", "status")
            return [dict({key: row.snapshot[key] for key in fields},
                         revision=row.revision, saved_at=row.created_at.isoformat()) for row in rows]

    def delete_trip(self, session, trip_id):
        with self.lock:
            self._check(session)
            with transaction(self.engine) as conn:
                cid = store.run(conn, """SELECT c.id FROM conversations c JOIN trips t ON t.conversation_id=c.id
                                         WHERE c.owner=:owner AND t.id=:tid""",
                                owner=session.owner, tid=trip_id).scalar()
                if not cid:
                    raise Rejected(404)
                if session.conversations[str(cid)].busy:
                    raise Rejected(409)
                store.run(conn, "DELETE FROM conversations WHERE owner=:owner AND id=:cid",
                          owner=session.owner, cid=cid)
            session.conversations.pop(str(cid), None)

    def submit(self, session, cid, goal, request_id, finish, progress=None, requirements=None):
        """Reserve before submission. Only the worker releases a submitted reservation."""
        expires = min(time.monotonic()+self.seconds, ops.deadline.get() or float("inf"))
        with self.lock:
            self._check(session)
            if time.monotonic() >= expires:
                raise Rejected(504)
            conversations = session.conversations
            if cid is not None and cid not in conversations:
                raise Rejected(404)
            if cid is not None and conversations[cid].busy:
                raise Rejected(409)
            if self.closed or self.active >= self.capacity:
                raise Rejected(503)
            idle = None
            if cid is None:
                if len(conversations) >= self.max_conversations:
                    saved = store.saved(self.engine,session.owner)
                    idle = next((i for i, c in conversations.items() if not c.busy and i not in saved), None)
                    if idle is None:
                        raise Rejected(503)
                conversation = Conversation()
            else:
                conversation = conversations[cid]
            memory = store.reserve(self.engine, session.owner, conversation.id, self.clock(), cid is None, idle)
            if memory is None:
                raise Rejected(404)
            if idle:
                del conversations[idle]
            conversations.pop(conversation.id, None)
            conversations[conversation.id] = conversation
            if time.monotonic() >= expires:
                raise Rejected(504)
            conversation.busy = True
            self.active += 1
            ops.record("active",self.active)

            def release():
                with self.lock:
                    conversation.busy = False
                    self.active -= 1
                    ops.record("active",self.active)
                    self._prune(self.clock())

            def execute():
                token = ops.deadline.set(expires)
                identity = ops.request.set(request_id)
                from app.core.provider_limits import plan_budget, usage
                budget = plan_budget(goal)
                usage_token = usage.set(budget)
                exhausted = ops.quota_event.set(ops.Event())

                def denied():
                    return Rejected(429, budget.get("fatal"))

                stage = "requirements"
                try:
                    ops.remaining()
                    from app.services.requirements import revise
                    if requirements:
                        memory.requirements, memory.source = requirements, "explicit"
                    else:
                        memory.requirements, memory.source = revise(memory.requirements, goal)
                    stage = "graph"
                    result = self.coordinator.run_full(
                        user_goal=goal, thread_id=conversation.id, request_id=request_id,
                        memory=memory, on_progress=progress,
                    )
                    ops.remaining()
                    if ops.quota_event.get().is_set():
                        raise denied()
                    stage = "response"
                    private = [v for k, v in vars(settings).items()
                               if k.endswith(("_api_key", "_api_token")) and v]
                    if secret := os.getenv("WAYFARER_SESSION_SECRET"):
                        private.append(secret)
                    private.append(os.environ["WAYFARER_DATABASE_URL"])

                    def clean(value):
                        return public_data(value, private)

                    response = clean(finish(dict(result, _validated=memory.requirements, _source=memory.source), conversation.id))
                    if ops.quota_event.get().is_set():
                        raise denied()
                    blocked = budget["blocked"].copy()
                    if blocked:
                        data = response.get("structured_data") or {}
                        if not has_travel_results(data):
                            raise Rejected(429, next(iter(blocked.values())))
                        data["provider_issues"] = [
                            {"provider": name, "reason": blocked[name]} for name in sorted(blocked)
                        ]
                        response["status"] = data["status"] = "partial"
                        if data.get("planning"):
                            data["planning"]["feasibility"] = "provisional"
                    try:
                        if len(json.dumps(response, allow_nan=False).encode()) > 1_000_000:
                            raise Rejected(502)
                    except (TypeError, ValueError):
                        raise Rejected(502) from None
                    stage = "persistence"
                    memory.trim()
                    with self.lock:
                        if session.revoked or session.expires <= self.clock():
                            if "conversation_id" in response:
                                raise Rejected(401)
                            return response
                        ops.remaining()
                        if not store.commit(self.engine, session.owner, conversation.id, request_id,
                                            memory, response, self.clock(), clean):
                            raise Rejected(409)
                    return response
                except ops.QuotaExceeded:
                    raise denied() from None
                except ops.ModelFailure as exc:
                    raise (denied() if ops.quota_event.get().is_set() else Rejected(exc.status)) from None
                except TimeoutError as exc:
                    ops.diagnose(stage, exc)
                    ops.record("worker_timeout")
                    raise Rejected(504) from None
                except Exception as exc:
                    if not isinstance(exc, Rejected):
                        ops.diagnose(stage, exc)
                    if ops.quota_event.get().is_set():
                        raise denied() from None
                    if time.monotonic() >= expires:
                        ops.record("worker_timeout")
                        raise Rejected(504) from None
                    raise
                finally:
                    release()
                    ops.deadline.reset(token)
                    usage.reset(usage_token)
                    ops.quota_event.reset(exhausted)
                    ops.request.reset(identity)

            try:
                job = self.pool.submit(execute)
                job.expires = expires
                return conversation.id, job
            except Exception:
                release()
                raise

    def close(self):
        with self.lock:
            self.closed = True
        self.pool.shutdown(wait=True)
        with self.lock:
            self.sessions.clear()
            self.issued.clear()
        self.engine.dispose()
