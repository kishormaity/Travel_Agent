"""In-memory K1 simulation only. No HTTP, model, MCP, storage or real adapters."""
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from threading import Lock

from app.schemas.booking import (
    Access, Action, Adapter, Intent, Match, Offer, Receipt, Scope, State, Terms, match,
)


def require(condition):
    if not condition:
        raise PermissionError("Booking unavailable")


def sandbox_checkout(receipt: Receipt) -> str:
    """Accept only the exact returned synthetic destination. Never navigate or follow it."""
    require(receipt.provider == "sandbox" and receipt.authoritative
            and receipt.state is State.AWAITING_PAYMENT and receipt.checkout_url
            and re.fullmatch(r"https://checkout\.example\.invalid/session/[A-Za-z0-9_-]{8,96}",
                             receipt.checkout_url))
    return receipt.checkout_url


class Sandbox:
    """One per trusted test service. The injected verifier stands in for a human ceremony."""

    def __init__(self, provider: Adapter, verify: Callable[[Scope, str, object], bool],
                 authenticated: Callable[[Scope], bool], clock=lambda: datetime.now(timezone.utc)):
        require(provider.discover().provider == "sandbox")
        self._provider = provider
        self._verify = verify
        self._authenticated = authenticated
        self._clock = clock
        self._lock = Lock()
        self._records = {}

    def begin(self, scope: Scope, selected: Terms, native_id: str, action: Action,
              *, cancellation_fee: int | None = None):
        scope = Scope.model_validate(scope)
        key = (scope.owner, scope.conversation, scope.component)
        with self._lock:
            require(self._authenticated(scope) is True)
            previous = self._records.get(key)
            if previous:
                require(previous.scope == scope)
                if previous.state is State.HELD:
                    require(action is Action.CREATE and self._clock() < previous._hold_until)
                elif previous.state is State.BOOKING_CREATED:
                    require(action is Action.CHECKOUT)
                elif previous.state is State.CONFIRMED:
                    require(action is Action.CANCEL)
                else:
                    require(False)
            else:
                require(action in (Action.PREPARE, Action.CREATE))
            caps = self._provider.discover()
            require(caps.provider == "sandbox" and caps.access(action) is Access.STATE_CHANGING
                    and caps.access(Action.LOOKUP) is Access.READ_ONLY)
            quote = Offer.model_validate(self._provider.lookup(native_id))
            require(quote.provider == caps.provider and quote.native_id == native_id
                    and match(selected, quote, self._clock()) is Match.EXACT)
            if previous:
                require(previous.intent.offer.native_id == native_id
                        and previous.intent.offer.terms.model_dump_json() == quote.terms.model_dump_json())
            if action is Action.CANCEL:
                require(caps.access(Action.CANCELLATION_QUOTE) is Access.READ_ONLY
                        and self._provider.cancellation_quote(previous.reference) == cancellation_fee)
            intent = Intent(scope=scope, offer=quote, action=action,
                            reference=previous.reference if previous else None,
                            cancellation_fee=cancellation_fee)
            record = _Attempt(self, intent)
            if previous and previous.state is State.HELD:
                record._deadline = min(record._deadline, previous._hold_until)
            self._records[key] = record
            return record


class _Attempt:
    def __init__(self, service: Sandbox, intent: Intent):
        self._service = service
        self._intent = intent
        self._state = State.DRAFT
        self._reference = None
        self._hold_until = None
        self._attempt = token_urlsafe(32)
        self._grant = None
        self._deadline = intent.offer.expires
        self._challenge = sha256((self._attempt + intent.model_dump_json()).encode()).hexdigest()

    @property
    def scope(self):
        return self._intent.scope

    @property
    def intent(self):
        return self._intent

    @property
    def reference(self):
        return self._reference

    @property
    def state(self):
        return self._state

    def _check(self, actor, *states):
        key = (self.scope.owner, self.scope.conversation, self.scope.component)
        require(self._service._records.get(key) is self)
        require(type(actor) is Scope and actor == self.scope and self.state in states)
        require(self._service._authenticated(actor) is True)

    def _fresh(self):
        now = self._service._clock()
        if now >= self._deadline or not self.intent.offer.current(now):
            self._state = State.EXPIRED
            self._grant = None
            require(False)
        return now

    def request(self, actor: Scope) -> str:
        with self._service._lock:
            self._check(actor, State.DRAFT)
            self._fresh()
            self._state = State.AWAITING_APPROVAL
            return self._challenge

    def reject(self, actor: Scope):
        with self._service._lock:
            self._check(actor, State.AWAITING_APPROVAL, State.APPROVED)
            self._grant = None
            self._state = State.REJECTED

    def approve(self, actor: Scope, proof: object) -> str:
        with self._service._lock:
            self._check(actor, State.AWAITING_APPROVAL)
            require(self._service._verify(actor, self._challenge, proof) is True)
            now = self._fresh()
            self._deadline = min(self._deadline, now + timedelta(minutes=5))
            secret = token_urlsafe(32)
            self._grant = sha256(secret.encode()).digest()
            self._state = State.APPROVED
            return secret

    def submit(self, actor: Scope, grant: str):
        with self._service._lock:
            self._check(actor, State.APPROVED)
            self._fresh()
            require(type(grant) is str and compare_digest(sha256(grant.encode()).digest(), self._grant))
            provider = self._service._provider
            caps = provider.discover()
            require(caps.provider == "sandbox" and caps.access(self.intent.action) is Access.STATE_CHANGING
                    and caps.access(Action.LOOKUP) is Access.READ_ONLY)
            old = self.intent.offer
            self._grant = None
            self._state = State.EXPIRED  # Fail closed on invalid or unavailable revalidation.
            current = Offer.model_validate(provider.lookup(old.native_id))
            if self.intent.action is Action.CANCEL:
                require(caps.access(Action.CANCELLATION_QUOTE) is Access.READ_ONLY
                        and provider.cancellation_quote(self.intent.reference) == self.intent.cancellation_fee)
            now = self._fresh()
            require(current.current(now) and current.observed >= old.observed
                    and current.model_dump_json(exclude={"observed"}) == old.model_dump_json(exclude={"observed"}))
            require(self._service._authenticated(actor) is True)
            self._state = State.PREPARING
            try:
                receipt = provider.submit(self.intent, self._attempt)
                return self._apply(receipt, status=False)
            except Exception:
                self._state = State.STATUS_UNKNOWN
                return self.state

    def reconcile(self, actor: Scope):
        with self._service._lock:
            self._check(actor, State.STATUS_UNKNOWN, State.BOOKING_CREATED, State.AWAITING_PAYMENT)
            provider = self._service._provider
            caps = provider.discover()
            require(caps.provider == "sandbox" and caps.access(Action.STATUS) is Access.READ_ONLY)
            try:
                return self._apply(provider.status(self._attempt), status=True)
            except Exception:
                self._state = State.STATUS_UNKNOWN
                return self.state

    def _apply(self, receipt, *, status):
        r = Receipt.model_validate(receipt)
        offer = self.intent.offer
        require(r.authoritative and r.attempt == self._attempt and r.provider == offer.provider
                and r.native_id == offer.native_id and r.party_digest == self.scope.party_digest
                and r.terms.model_dump_json() == offer.terms.model_dump_json())
        if self.reference:
            require(self.reference == r.reference)
        if self.intent.action in (Action.CANCEL, Action.CHECKOUT):
            require(self.intent.reference == r.reference)
        allowed = {
            Action.PREPARE: {State.HELD},
            Action.CREATE: {State.BOOKING_CREATED},
            Action.CHECKOUT: {State.AWAITING_PAYMENT},
            Action.CANCEL: set(),
        }[self.intent.action]
        if status:
            if self.intent.action in (Action.CREATE, Action.CHECKOUT):
                allowed.update((State.AWAITING_PAYMENT, State.CONFIRMED))
            if self.intent.action is Action.CANCEL:
                allowed.add(State.CANCELLED)
            allowed.add(State.EXPIRED)
        if self.state is State.AWAITING_PAYMENT:
            allowed.discard(State.BOOKING_CREATED)
        require(r.state in allowed or r.state is State.FAILED)
        if r.state is State.HELD:
            require(r.hold_until and self._service._clock() < r.hold_until)
            self._hold_until = r.hold_until
        if r.state is State.CONFIRMED:
            require(status and r.issued)
        if r.checkout_url is not None:
            sandbox_checkout(r)
        self._reference = r.reference
        self._state = r.state
        return self.state
