import pytest
from pydantic import ValidationError
from app.api.v1.endpoints.trips import CreateTripRequest


def test_empty_destination_rejected():
    with pytest.raises(ValidationError):
        CreateTripRequest(destination="")


def test_negative_budget_and_zero_travelers_rejected():
    with pytest.raises(ValidationError):
        CreateTripRequest(destination="Goa", budget=-5000, days=-10, travelers=0, adults=-2)


@pytest.mark.parametrize("field,value", [
    ("destination", "  "), ("destination", "x"*201), ("origin", " "),
    ("budget", 0), ("budget", -1), ("budget", float("nan")), ("budget", float("inf")),
    ("budget", True), ("days", 0), ("days", 32), ("travelers", 0), ("travelers", 10),
    ("adults", 0), ("adults", 10), ("children", -1), ("infants", -1),
    ("start_date", "2027-02-29"), ("end_date", "junk"), ("currency", "ZZZ"),
    ("currency", "EU"), ("trip_type", "open"), ("cabin_class", "cheap"),
    ("max_stops", "unlimited"), ("custom_notes", "x"*2001), ("owner_id", "forged"),
])
def test_invalid_field(field, value):
    with pytest.raises(ValidationError):
        CreateTripRequest(**{"destination": "Goa", field: value})


@pytest.mark.parametrize("values", [
    dict(travelers=2, adults=1), dict(children=9, adults=1),
    dict(start_date="2027-01-12", end_date="2027-01-11"),
    dict(start_date="2027-01-01", end_date="2027-01-03", days=8),
    dict(end_date="2027-01-11"), dict(trip_type="oneway", start_date="2027-01-01", end_date="2027-01-10"),
])
def test_invalid_combination(values):
    with pytest.raises(ValidationError):
        CreateTripRequest(destination="Goa", **values)


@pytest.mark.parametrize("payload", [{"message": " "}, {"message": "x"*4001},
                                     {"message": "hi", "conversation_id": "session-default"}])
def test_chat_fields(payload):
    from app.api.v1.endpoints.chat import ChatApiRequest
    with pytest.raises(ValidationError):
        ChatApiRequest(**payload)


def test_valid_combinations():
    for start, end in [("2027-01-10", "2027-01-12"), ("10 Jan 2027", "12 Jan 2027")]:
        trip = CreateTripRequest(destination="Goa", start_date=start, end_date=end, adults=2, children=1)
        assert trip.days == trip.travelers == 3
    assert CreateTripRequest(destination="Goa", travelers=3).adults == 3
