"""Strict offer snapshots for offline matching. No provider or transport is registered."""
from datetime import date, datetime
from enum import Enum, auto
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S(?:[^\r\n]*\S)?$")]
Airport = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Count = Annotated[int, Field(gt=0, le=999)]
Amount = Annotated[int, Field(ge=0, le=10**15)]


class Snapshot(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid",
                              revalidate_instances="always", allow_inf_nan=False)


Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class Leg(Snapshot):
    origin: Airport
    destination: Airport
    number: Text
    departure: AwareDatetime
    arrival: AwareDatetime
    cabin: Text
    baggage: Text
    journey: Count

    @model_validator(mode="after")
    def valid(self):
        if self.origin == self.destination or self.arrival <= self.departure:
            raise ValueError("Invalid flight segment")
        return self


class Flight(Snapshot):
    legs: tuple[Leg, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def valid(self):
        if self.legs[0].journey != 1:
            raise ValueError("Missing first journey")
        for a, b in zip(self.legs, self.legs[1:]):
            if (a.arrival > b.departure or b.journey not in (a.journey, a.journey + 1)
                    or (a.journey == b.journey and a.destination != b.origin)):
                raise ValueError("Inconsistent flight sequence")
        return self


class Stay(Snapshot):
    # A trusted property crosswalk must establish the canonical property identity.
    property_key: Text
    city: Text
    country: Text
    latitude_e6: int = Field(ge=-90_000_000, le=90_000_000)
    longitude_e6: int = Field(ge=-180_000_000, le=180_000_000)
    check_in: date
    check_out: date
    category: Text
    meals: Text
    rooms: Count
    available_rooms: Count
    guests_per_room: Count

    @model_validator(mode="after")
    def valid(self):
        if self.check_out <= self.check_in or self.available_rooms < self.rooms:
            raise ValueError("Uncovered stay")
        return self


class Total(Snapshot):
    """Mandatory monetary components in the same currency's minor units."""
    currency: Currency
    base: Amount
    taxes: Amount
    mandatory_fees: Amount
    total: Amount
    scope: Literal["whole_party_journey", "whole_party_stay"]

    @model_validator(mode="after")
    def valid(self):
        if self.total != self.base + self.taxes + self.mandatory_fees:
            raise ValueError("Incomplete price")
        return self


class Terms(Snapshot):
    product: Flight | Stay
    adults: Count
    children: int = Field(ge=0, le=999)
    infants: int = Field(ge=0, le=999)
    cancellation: Text
    conditions: Text
    price: Total

    @model_validator(mode="after")
    def valid(self):
        stay = isinstance(self.product, Stay)
        if stay != (self.price.scope == "whole_party_stay"):
            raise ValueError("Wrong price coverage")
        if stay and self.product.rooms * self.product.guests_per_room < self.adults + self.children + self.infants:
            raise ValueError("Insufficient capacity")
        return self


class Offer(Snapshot):
    provider: Text
    native_id: Text
    terms: Terms
    observed: AwareDatetime
    expires: AwareDatetime
    available: bool
    evidence: Literal["native", "estimated", "unknown"]

    def current(self, now: datetime) -> bool:
        return self.evidence == "native" and self.available and self.observed <= now < self.expires


class Match(Enum):
    EXACT = auto()
    SEPARATE_OFFER = auto()
    UNVERIFIED = auto()


def match(selection: Terms, candidate: Offer, now: datetime) -> Match:
    """Only the candidate supplies a provider-native ID. Preserve local offsets."""
    candidate = Offer.model_validate(candidate)
    selection = Terms.model_validate(selection)
    if not candidate.current(now):
        return Match.UNVERIFIED
    if selection.model_dump_json() != candidate.terms.model_dump_json():
        return Match.SEPARATE_OFFER
    return Match.EXACT


class Action(Enum):
    LOOKUP = auto()
    STATUS = auto()
    CANCELLATION_QUOTE = auto()
    PREPARE = auto()
    CREATE = auto()
    CHECKOUT = auto()
    CANCEL = auto()


class Access(Enum):
    UNSUPPORTED = auto()
    READ_ONLY = auto()
    STATE_CHANGING = auto()


class Capabilities(Snapshot):
    provider: Text
    supported: frozenset[Action] = frozenset()

    def access(self, action: Action) -> Access:
        if action not in self.supported:
            return Access.UNSUPPORTED
        if action in (Action.LOOKUP, Action.STATUS, Action.CANCELLATION_QUOTE):
            return Access.READ_ONLY
        return Access.STATE_CHANGING


class State(Enum):
    DRAFT = auto()
    AWAITING_APPROVAL = auto()
    APPROVED = auto()
    PREPARING = auto()
    HELD = auto()
    BOOKING_CREATED = auto()
    AWAITING_PAYMENT = auto()
    CONFIRMED = auto()
    REJECTED = auto()
    EXPIRED = auto()
    FAILED = auto()
    STATUS_UNKNOWN = auto()
    CANCELLED = auto()


class Scope(Snapshot):
    owner: Text
    conversation: Text
    revision: Text
    component: Text
    party_digest: Text


class Intent(Snapshot):
    scope: Scope
    offer: Offer
    action: Action
    reference: Text | None = None
    cancellation_fee: Amount | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.action is Action.CANCEL:
            if self.reference is None or self.cancellation_fee is None:
                raise ValueError("Explicit cancellation quote required")
        elif self.cancellation_fee is not None:
            raise ValueError("Unexpected cancellation fee")
        return self


class Receipt(Snapshot):
    attempt: Text
    provider: Text
    native_id: Text
    reference: Text
    state: State
    terms: Terms
    party_digest: Text
    authoritative: bool
    hold_until: AwareDatetime | None = None
    issued: bool = False
    checkout_url: Text | None = None


class Adapter(Protocol):
    """Future port. No implementation in application code or planner registration."""
    def discover(self) -> Capabilities: ...
    def lookup(self, native_id: str) -> Offer: ...
    def cancellation_quote(self, reference: str) -> int: ...
    def submit(self, intent: Intent, attempt: str) -> Receipt: ...
    def status(self, attempt: str) -> Receipt: ...
