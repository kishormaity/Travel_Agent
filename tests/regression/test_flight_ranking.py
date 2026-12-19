import pytest
from app.schemas.flight import NormalizedFlightOffer
from app.agents.flight.normalizer import rank_flight_offers
from app.services.request_normalizer import resolve_airport_code


def offer(price, currency="INR", **kw):
    return NormalizedFlightOffer(airline="Test", origin="DEL", destination="BLR",
        departure_time="12:00", arrival_time="13:00", price=price, currency=currency, **kw)


@pytest.mark.parametrize("bad", [None, -1, 0, float("nan"), float("inf")])
def test_invalid(bad):
    ranked = rank_flight_offers([offer(bad)])
    assert not ranked["cheapest"] and not ranked["fastest"] and not ranked["best_value"]


def test_comparable():
    assert not rank_flight_offers([offer(2, "USD"), offer(200)])["cheapest"]
    assert not rank_flight_offers([offer(2, None)])["cheapest"]


def test_round_total():
    first = offer(None, is_round_trip=True, total_round_trip_price=300)
    second = offer(400, is_round_trip=True, total_round_trip_price=400)
    assert rank_flight_offers([second, first, first])["cheapest"] == [first, second]


def test_airport_identity():
    assert resolve_airport_code("UDI") == "UDI"
    assert resolve_airport_code("Udaipur") == "UDR"
