"""Process-local anonymous sessions and synchronous graph admission."""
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

from app.memory import ConversationMemory
from app.core.config import settings


_PRIVATE_KEYS = {
    "apikey", "accesstoken", "token", "authorization", "headers", "password", "secret",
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


class Rejected(Exception):
    def __init__(self, status: int):
        self.status = status


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: str(uuid4()))
    memory: ConversationMemory = field(default_factory=ConversationMemory)
    busy: bool = False
    trip: dict | None = None


@dataclass
class Visitor:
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
        self.capacity = limit("MAX_EXECUTIONS", 4, 32)
        self.max_sessions = limit("MAX_SESSIONS", 256, 4096)
        self.max_conversations = limit("MAX_CONVERSATIONS", 8, 32)
        self.issue_rate = limit("SESSIONS_PER_MINUTE", 30, 600)
        self.issued = deque()
        self.sessions: dict[str, Visitor] = {}
        self.lock = RLock()
        self.active = 0
        self.closed = False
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
            self.sessions[owner] = Visitor(exp)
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
            session = self.sessions.get(owner)
            if (not session or session.revoked or not int(issued) <= now < int(expires)
                    or int(expires) != session.expires or int(expires) - int(issued) != self.ttl):
                self._prune(now)
                raise Rejected(401)
            while session.requests and session.requests[0] <= now - 60:
                session.requests.popleft()
            if len(session.requests) >= self.rate:
                raise Rejected(429)
            session.requests.append(now)
            return session

    def revoke(self, session):
        with self.lock:
            session.revoked = True
            self._prune(self.clock())

    def trips(self, session):
        with self.lock:
            return [c.trip for c in session.conversations.values() if c.trip is not None]

    def submit(self, session, cid, goal, request_id, finish, progress=None):
        """Reserve before submission. Only the worker releases a submitted reservation."""
        with self.lock:
            if session.revoked or session.expires <= self.clock():
                raise Rejected(401)
            conversations = session.conversations
            if cid is not None and cid not in conversations:
                raise Rejected(404)
            if cid is not None and conversations[cid].busy:
                raise Rejected(409)
            if self.closed or self.active >= self.capacity:
                raise Rejected(503)
            if cid is None:
                if len(conversations) >= self.max_conversations:
                    idle = next((i for i, c in conversations.items() if not c.busy), None)
                    if idle is None:
                        raise Rejected(503)
                    del conversations[idle]
                conversation = Conversation()
            else:
                conversation = conversations.pop(cid)
            conversations[conversation.id] = conversation
            conversation.busy = True
            self.active += 1

            def release():
                with self.lock:
                    conversation.busy = False
                    self.active -= 1
                    self._prune(self.clock())

            def execute():
                try:
                    result = self.coordinator.run_full(
                        user_goal=goal, thread_id=conversation.id, request_id=request_id,
                        memory=conversation.memory, on_progress=progress,
                    )
                    private = [v for k, v in vars(settings).items()
                               if k.endswith(("_api_key", "_api_token")) and v]
                    if secret := os.getenv("WAYFARER_SESSION_SECRET"):
                        private.append(secret)
                    response = public_data(finish(result, conversation.id), private)
                    if len(json.dumps(response, allow_nan=False, default=str)) > 1_000_000:
                        raise Rejected(502)
                    if "trip_id" in response:
                        with self.lock:
                            conversation.trip = response
                    return response
                finally:
                    release()

            try:
                return conversation.id, self.pool.submit(execute)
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
