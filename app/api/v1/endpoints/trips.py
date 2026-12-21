from app.core import operations as ops
import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4

from babel.numbers import list_currencies
from fastapi import Query, APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.security import visitor
from app.core.latency_profiler import LatencyProfiler
from app.services.orchestration import Rejected
from app.services.trip_extractor import extract_structured_trip_data

router = APIRouter(tags=["Trips"])


class CreateTripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    destination: str = Field(min_length=1, max_length=200)
    origin: str = Field(default="Delhi (DEL)", min_length=1, max_length=160)
    budget: float | None = Field(default=90000.0, gt=0, le=1_000_000_000, allow_inf_nan=False)
    currency: str = Field(default="INR", pattern="^[A-Z]{3}$")
    start_date: date | None = None
    end_date: date | None = None
    days: int = Field(default=7, ge=1, le=31)
    travelers: int = Field(default=1, ge=1, le=9)
    rooms: int | None = Field(default=None, gt=0)
    adults: int = Field(default=1, ge=1, le=9)
    children: int = Field(default=0, ge=0, le=8)
    infants: int = Field(default=0, ge=0, le=8)
    cabin_class: Literal["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"] = "ECONOMY"
    max_stops: Literal["ANY", "NON_STOP", "ONE_STOP", "TWO_PLUS_STOPS"] = "ANY"
    trip_type: Literal["roundtrip", "oneway"] = "roundtrip"
    custom_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("currency")
    @classmethod
    def known_currency(cls, value):
        if value not in list_currencies() or value in {"XXX", "XTS"}:
            raise ValueError("Unknown currency")
        return value

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def parse_date(cls, value):
        if value is None or type(value) is date:
            return value
        if isinstance(value, str) and len(value) <= 12:
            for fmt in ("%Y-%m-%d", "%d %b %Y"):
                try:
                    return datetime.strptime(value, fmt).date()
                except ValueError:
                    pass
        raise ValueError("Invalid date")

    @model_validator(mode="after")
    def consistency(self):
        supplied = self.model_fields_set
        if "travelers" in supplied and "adults" not in supplied:
            self.adults = self.travelers - self.children - self.infants
        total = self.adults + self.children + self.infants
        if self.adults < 1 or total > 9 or ("travelers" in supplied and self.travelers != total):
            raise ValueError("Inconsistent passengers")
        self.travelers = total
        if self.end_date:
            if not self.start_date or self.trip_type == "oneway":
                raise ValueError("Unexpected return date")
            span = (self.end_date - self.start_date).days + 1
            if not 1 <= span <= 31 or ("days" in supplied and self.days != span):
                raise ValueError("Inconsistent trip length")
            self.days = span
        return self


class TripFormRequest(CreateTripRequest):
    """Strict boundary for new submissions. Historical chat facts can be partial."""
    origin: str = Field(min_length=1, max_length=160)
    start_date: date
    budget: float = Field(gt=0, le=1_000_000_000, allow_inf_nan=False)
    currency: Literal["INR"] = "INR"
    travelers: int = Field(ge=1, le=9)
    adults: int = Field(ge=1, le=9)
    children: int = Field(ge=0, le=8)
    infants: int = Field(ge=0, le=8)
    cabin_class: Literal["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"]
    max_stops: Literal["ANY", "NON_STOP", "ONE_STOP", "TWO_PLUS_STOPS"]
    trip_type: Literal["roundtrip", "oneway"]
    days: int = Field(default=1, ge=1, le=31)
    rooms: int | None = Field(default=None, gt=0, le=1000)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def iso_date(cls, value):
        if isinstance(value, str) and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Use YYYY-MM-DD")
        return value

    @field_validator("start_date")
    @classmethod
    def not_past(cls, value):
        if value < datetime.now(timezone(timedelta(hours=5, minutes=30))).date():
            raise ValueError("Departure date is in the past")
        return value

    @field_validator("origin", "destination")
    @classmethod
    def airport(cls, value):
        from app.services.requirements import form_airport
        if not form_airport(value):
            raise ValueError("Unsupported or mismatched airport")
        return value

    @model_validator(mode="after")
    def journey(self):
        from app.services.request_normalizer import KNOWN_AIRPORTS
        from app.services.requirements import form_airport
        if KNOWN_AIRPORTS[form_airport(self.origin)] == KNOWN_AIRPORTS[form_airport(self.destination)]:
            raise ValueError("Choose different cities")
        if self.trip_type == "roundtrip" and (not self.end_date or self.end_date <= self.start_date):
            raise ValueError("Return must follow departure")
        if self.infants > self.adults:
            raise ValueError("At most one infant per adult")
        return self


class TripResponse(BaseModel):
    trip_id: str
    conversation_id: str
    destination: str
    origin: str | None
    budget: float | None
    currency: str
    days: int
    travelers: int
    status: str
    itinerary_markdown: str | None = None
    structured_data: dict[str, Any] = Field(default_factory=dict)
    latency: dict[str, Any] | None = None


def trip_goal(payload: CreateTripRequest) -> str:
    # Extract & resolve Destination & Origin directly from input boxes
    from app.services.request_normalizer import KNOWN_AIRPORTS, CITY_TO_AIRPORT

    dest_raw = str(payload.destination).strip()
    dest_upper = dest_raw.upper()
    if dest_upper in KNOWN_AIRPORTS:
        dest_display = f"{KNOWN_AIRPORTS[dest_upper][0]} ({dest_upper})"
    elif dest_raw.lower() in CITY_TO_AIRPORT and dest_raw != "GOA":
        iata = CITY_TO_AIRPORT[dest_raw.lower()]
        dest_display = f"{dest_raw.title()} ({iata})"
    else:
        dest_display = dest_raw

    orig_raw = str(payload.origin or "Delhi (DEL)").strip()
    orig_upper = orig_raw.upper()
    if orig_upper in KNOWN_AIRPORTS:
        orig_display = f"{KNOWN_AIRPORTS[orig_upper][0]} ({orig_upper})"
    else:
        orig_display = orig_raw

    passengers_summary = []
    if payload.adults > 0:
        passengers_summary.append(f"{payload.adults} adult{'s' if payload.adults > 1 else ''}")
    if payload.children > 0:
        passengers_summary.append(f"{payload.children} child{'ren' if payload.children > 1 else ''}")
    if payload.infants > 0:
        passengers_summary.append(f"{payload.infants} infant{'s' if payload.infants > 1 else ''}")
    passengers_str = ", ".join(passengers_summary) if passengers_summary else f"{payload.travelers} travelers"

    trip_type_label = "round-trip" if payload.trip_type == "roundtrip" else "one-way"

    # Cabin class display (always explicit)
    cabin_str = (payload.cabin_class or "Economy").replace("_", " ").title()

    # Flight stops display (always explicit)
    if payload.max_stops and payload.max_stops.upper() in ("NON_STOP", "DIRECT", "0"):
        stops_str = "Non-Stop direct flights only"
    elif payload.max_stops and payload.max_stops.upper() in ("ONE_STOP", "1"):
        stops_str = "Up to 1 stop"
    elif payload.max_stops and payload.max_stops.upper() in ("TWO_PLUS_STOPS", "2"):
        stops_str = "Up to 2 stops"
    else:
        stops_str = "Any Stops"

    dates_str = (
        f"{payload.start_date} to {payload.end_date} ({payload.days} days)"
        if payload.start_date and payload.end_date
        else f"{payload.days} days" + (f" starting {payload.start_date}" if payload.start_date else "")
    )

    budget_val = payload.budget if payload.budget is not None else "unspecified"

    user_goal = (
        f"Trip Planning Request from Form Input:\n"
        f"- Target Destination: {dest_display}\n"
        f"- Departure Origin: {orig_display}\n"
        f"- Travel Dates: {dates_str}\n"
        f"- Trip Type: {trip_type_label}\n"
        f"- Travelers: {passengers_str}\n"
        f"- Cabin Class: {cabin_str}\n"
        f"- Flight Stops: {stops_str}\n"
        f"- Total Budget: {payload.currency} {budget_val}"
    )
    if payload.rooms is not None:
        user_goal += f"\n- Requested accommodation: {payload.rooms} rooms"
    if payload.custom_notes:
        user_goal += f"\n- Special Notes: {payload.custom_notes}"

    return user_goal


@router.post("/trips", response_model=TripResponse)
async def create_trip(payload: TripFormRequest, request: Request, session=Depends(visitor)):
    trip_id = "trip-" + uuid4().hex
    goal = trip_goal(payload)
    profiler = LatencyProfiler(trace_id=request.state.request_id)
    profiler.mark("request_preparation")

    def finish(result, cid):
        profiler.mark("graph_execution")
        text = result.get("final_response")
        if not text:
            raise Rejected(502)
        plan = result.get("execution_plan")
        validation = result.get("validation_result")
        if validation is not None and not validation.valid:
            # Keep a useful partial plan if only a later repair failed.
            if not plan or not any(t.status == "completed" for t in plan.tasks.values()):
                raise Rejected(502)
        if plan:
            for task in plan.tasks.values():
                if task.execution_time:
                    profiler.record_tool(f"{task.tool_name} (Task #{task.id})", task.execution_time)
        data = extract_structured_trip_data(user_goal=goal, final_response=text,
                                            execution_plan=plan, trip_id=trip_id, form=payload)
        profiler.mark("structured_extraction")
        data["latency"] = profiler.get_summary()
        return TripResponse(
            trip_id=trip_id, conversation_id=cid, destination=payload.destination,
            origin=payload.origin, budget=payload.budget, currency=payload.currency,
            days=payload.days, travelers=payload.travelers, status=data.get("status", "estimated"),
            itinerary_markdown=text, structured_data=data, latency=data["latency"],
        ).model_dump()

    _, job = await asyncio.to_thread(request.app.state.service.submit, session, None, goal, request.state.request_id, finish, None,
                                     payload.model_dump(mode='json', exclude={'custom_notes'}))
    return await ops.await_job(job)


@router.get("/trips/{trip_id}", response_model=TripResponse)
def get_trip(trip_id: str, request: Request, session=Depends(visitor)):
    for trip in request.app.state.service.trips(session, trip_id):
        if trip["trip_id"] == trip_id:
            return trip
    raise Rejected(404)


@router.get("/trips")
def list_trips(request: Request, session=Depends(visitor), limit: int = Query(32, ge=1, le=32),
               offset: int = Query(0, ge=0, le=32)):
    return request.app.state.service.trips(session, limit=limit, offset=offset)

@router.delete("/trips/{trip_id}")
def delete_trip(trip_id: str, request: Request, session=Depends(visitor)):
    request.app.state.service.delete_trip(session, trip_id)
    return {"status": "deleted"}
