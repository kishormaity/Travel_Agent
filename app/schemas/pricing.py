"""Shared occupancy and price validation for provider and planning records."""
from datetime import date
from math import isfinite

from pydantic import BaseModel, Field, computed_field


def positive(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if isfinite(number) and number > 0 else None


def stay_length(start, end):
    if start and end:
        days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        if days <= 0:
            raise ValueError("Check-out must follow check-in")
        return days
    return None


class Occupancy(BaseModel):
    adults: int = Field(ge=1, le=9, strict=True)
    requested_rooms: int | None = Field(default=None, gt=0, strict=True)
    children: int = Field(default=0, ge=0)
    infants: int = Field(default=0, ge=0)

    @computed_field
    @property
    def recommended_rooms(self) -> int:
        return (self.adults + 1) // 2

    @computed_field
    @property
    def effective_rooms(self) -> int:
        return self.requested_rooms or self.recommended_rooms

    def details(self, filtered=False):
        return {**self.model_dump(), "provider_filters": {"adults": self.adults} if filtered else {},
                "occupancy_confirmed": False,
                "room_guidance": f"For {self.adults} adult(s), {self.recommended_rooms} room(s) is typical "
                f"assuming two adults per room. Do not assume {self.adults} separate rooms are needed. "
                "Confirm child, infant and room policies with the hotel."}
