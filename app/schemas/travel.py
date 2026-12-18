"""Additive, read-only J1 contracts. No transactional dispatch capability."""
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.flight import NormalizedFlightOffer
from app.schemas.pricing import Occupancy


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal["travel.v1"] = "travel.v1"


class Outcome(StrEnum):
    FOUND = "found"
    EMPTY = "empty"
    INCOMPLETE = "incomplete"
    FAILED = "failed"
    QUOTA = "quota_exhausted"
    TIMEOUT = "timeout"


class Provider(Contract):
    name: str = Field(min_length=1, max_length=100)
    native_id: str | None = None


class Capability(Contract):
    provider: Provider
    operation: Literal["flight_search", "hotel_search", "places", "transport", "route",
                       "matrix", "ticket_search", "weather", "currency"]
    read_only: Literal[True] = True


class Provenance(Contract):
    source: Provider
    retrieved_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None
    kind: Literal["retrieved", "cached", "estimated", "unknown"] = "unknown"
    missing: list[str] = Field(default_factory=list)

    def freshness(self, now: datetime):
        if self.expires_at and now >= self.expires_at:
            return "expired"
        if not self.retrieved_at or self.retrieved_at > now or not self.expires_at:
            return "unknown"
        return "current" if self.kind == "retrieved" else self.kind


class Price(Contract):
    amount: Decimal | None = Field(None, ge=0)
    currency: str | None = Field(None, pattern="^[A-Z]{3}$")
    scope: Literal["per_passenger","group","per_night","per_room","room_night",
                   "complete_stay","unknown"] = "unknown"
    quantity: int | None = Field(None, gt=0)
    travelers: int | None = Field(None, gt=0)
    taxes: Decimal | None = Field(None, ge=0)
    mandatory_fees: Decimal | None = Field(None, ge=0)
    all_in: bool | None = None


class Location(Contract):
    city: str
    country: str | None = None
    region: str | None = None
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)


class Offer(Contract):
    provenance: Provenance
    price: Price | None = None
    availability: Literal["available","unavailable","unknown"] = "unknown"


class FlightOffer(Offer):
    flight: NormalizedFlightOffer


class HotelOffer(Offer):
    location: Location
    occupancy: Occupancy
    check_in: str | None = None
    check_out: str | None = None


class Experience(Offer):
    location: Location
    name: str
    duration_minutes: int | None = Field(None, gt=0)
    slot: AwareDatetime | None = None


class Route(Contract):
    origin: Location
    destination: Location
    duration_minutes: int | None = Field(None, ge=0)
    provenance: Provenance


class Transportation(Offer):
    route: Route
    mode: str


def evidence(row, finished=None):
    source = row.get("provider") or row.get("data_source") or "unknown"
    stamp = row.get("retrieved_at")
    if stamp is None and isinstance(finished,(int,float)):
        stamp = datetime.fromtimestamp(finished, timezone.utc)
    native = row.get("provider_flight_id") or row.get("offer_id") or row.get("place_id")
    provider = Provider(name=str(source)[:100],native_id=str(native) if native else None)
    try:
        return Provenance(source=provider, retrieved_at=stamp, expires_at=row.get("expires_at"),
                          kind=row.get("price_source") or ("retrieved" if stamp else "unknown"))
    except ValueError:
        return Provenance(source=provider, missing=["invalid validity or price source"])
