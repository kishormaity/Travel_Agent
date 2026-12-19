import pytest
from app.services.trip_extractor import _calculate_budget_breakdown


def fare(price, direction="outbound", scope="per_passenger", currency="INR"):
    return dict(price=price, direction=direction, fare_scope=scope, currency=currency,
                price_source="retrieved", journey_scope="round_trip" if direction == "round_trip" else "one_way")


def cost(flights=(), hotels=(), **kwargs):
    return _calculate_budget_breakdown("", 90000, flights, hotels, 2, 5, **kwargs)


@pytest.mark.parametrize("offers,expected", [
    ([fare(5000)], 10000),
    ([fare(18000, "round_trip", "group")], 18000),
    ([fare(5200), fare(4900, "return")], 20200),
    ([fare(10.005, scope="group")], 10.01),
])
def test_fare(offers, expected):
    assert cost(offers)["categories"][0]["amount"] == expected


@pytest.mark.parametrize("rate,expected", [
    (dict(price_per_night=3800, room_scope="per_room", requested_rooms=1), 7600),
    (dict(total_price=7600, room_scope="all_rooms", requested_rooms=3), 7600),
    (dict(price_per_night=3800, room_scope="per_room", requested_rooms=3), 22800),
])
def test_stay(rate, expected):
    hotel = dict(**rate, currency="INR", price_source="retrieved",
                 check_in_date="2027-03-01", check_out_date="2027-03-03")
    assert cost(hotels=[hotel])["categories"][1]["amount"] == expected


@pytest.mark.parametrize("direction", ["outbound", "return"])
def test_missing_leg(direction):
    budget = cost([fare(5200, direction)], trip_type="round-trip")
    assert budget["categories"][0]["amount"] == 10400
    assert budget["categories"][0]["provenance"] == "partial"
    assert budget["is_within_budget"] is None


def test_currency_boundary():
    budget = cost([fare(100, currency="USD")], [dict(total_price=7600, currency="INR",
                  room_scope="all_rooms", price_source="retrieved")])
    assert budget["estimated_total"] is None
    assert budget["categories"][0]["currency"] == "USD"
    assert budget["known_subtotal"] == 7600 + 7400 + 11000 + 4000 + 4000


def test_unknown_scope():
    assert cost([fare(500, scope="unknown")])["categories"][0]["amount"] is None

def test_complete_total_and_verdict():
    budget = cost([fare(5200), fare(4900, "return")],
                  [dict(total_price=7600, currency="INR", room_scope="all_rooms", price_source="retrieved")])
    assert [c["amount"] for c in budget["categories"]] == [20200,7600,7400,11000,4000,4000]
    assert budget["estimated_total"] == 54200
    assert budget["difference"] == 35800 and budget["is_within_budget"] is True
    assert budget["provenance"] == "estimated"

JAIPUR = dict(city="Jaipur", check_in_date="2027-03-01", check_out_date="2027-03-03",
              total_price=7600, room_scope="all_rooms", price_source="retrieved", currency="INR")
UDAIPUR = dict(JAIPUR, city="Udaipur", check_in_date="2027-03-03", check_out_date="2027-03-05",
               total_price=8000)


def tour(*hotels):
    return cost([fare(5000)], hotels, destinations=["Jaipur", "Udaipur"])


def test_two_city_stays():
    budget = tour(JAIPUR, UDAIPUR)
    assert (budget["categories"][1]["amount"], budget["estimated_total"]) == (15600, 52000)
    assert budget["is_within_budget"] is True


def test_alternatives_and_nightly_rate():
    first = dict(JAIPUR, total_price=None, price_per_night=3800, room_scope="per_room", requested_rooms=1)
    budget = tour(first, dict(JAIPUR, total_price=9900), UDAIPUR)
    hotels = budget["categories"][1]
    assert hotels["amount"] == 15600
    assert [s["city"] for s in hotels["stays"]] == ["Jaipur", "Udaipur"]
    assert hotels["provenance"] == "retrieved"


def test_single_city_alternatives():
    full = dict(JAIPUR, check_out_date="2027-03-05")
    budget = cost([fare(5000)], [full, dict(full, total_price=9000)], destinations=["Jaipur"])
    assert budget["categories"][1]["amount"] == 7600
    assert budget["estimated_total"] == 44000


@pytest.mark.parametrize("other", [
    [], [dict(UDAIPUR, check_in_date=None)], [dict(UDAIPUR, total_price=None)],
    [dict(UDAIPUR, check_in_date="2027-03-02")], [dict(UDAIPUR, check_in_date="2027-03-04")],
    [dict(UDAIPUR, currency="USD")],
])
def test_uncertain_accommodation(other):
    budget = tour(JAIPUR, *other)
    assert budget["categories"][1]["provenance"] == "partial"
    assert budget["known_subtotal"] >= 44000
    assert budget["estimated_total"] is budget["is_within_budget"] is None
    if not other or other[0]["currency"] == "USD":
        assert budget["known_subtotal"] == 44000


@pytest.mark.parametrize("price", [None, 2000])
def test_distinct_outbound_routes(price):
    flights = [dict(fare(5000), origin="DEL", destination="JAI"),
               dict(fare(price), origin="JAI", destination="UDR")]
    budget = cost(flights, [JAIPUR, UDAIPUR])
    assert budget["categories"][0]["provenance"] == "partial"
    assert budget["estimated_total"] is budget["is_within_budget"] is None


@pytest.mark.parametrize("tool", ["search_hotels", "search_flights"])
def test_failed_search_cannot_disappear_from_coverage(tool):
    from types import SimpleNamespace
    from app.services.trip_extractor import extract_structured_trip_data

    def task(name, args, rows):
        return SimpleNamespace(tool_name=name, arguments=args, status="completed" if rows else "failed",
                               result=rows, error=None if rows else "offline")

    plan = SimpleNamespace(tasks={
        1: task("search_hotels", {"city":"Jaipur"}, [JAIPUR]),
        2: task("search_flights", {"departure_iata":"DEL","arrival_iata":"JAI"}, [fare(5000)]),
        3: task(tool, {"city":"Udaipur"} if tool == "search_hotels" else
                {"departure_iata":"JAI","arrival_iata":"UDR"}, []),
    })
    budget = extract_structured_trip_data("5-day trip to Jaipur for 2 adults", "Plan", plan)["budget"]
    assert budget["categories"][int(tool == "search_hotels")]["provenance"] == "partial"
    assert budget["estimated_total"] is budget["is_within_budget"] is None

def test_undated_quote_preserves_known_amount_only():
    budget = tour(dict(JAIPUR, check_in_date=None, check_out_date=None))
    assert budget["categories"][1]["provenance"] == "partial"
    assert budget["known_subtotal"] == 44000
    assert budget["estimated_total"] is budget["is_within_budget"] is None


def test_explicit_stays_must_align_with_trip():
    budget = tour(JAIPUR, UDAIPUR)
    assert budget["estimated_total"] == 52000
    shifted = cost([fare(5000)], [JAIPUR, UDAIPUR], trip_start="2027-03-02", trip_end="2027-03-06")
    assert shifted["estimated_total"] is shifted["is_within_budget"] is None


def test_two_reverse_searches_cover_round_trip():
    outbound = dict(fare(5200), origin="DEL", destination="JAI", departure_date="2027-03-01")
    inbound = dict(fare(4900, "return"), origin="JAI", destination="DEL", departure_date="2027-03-05")
    requests = [dict(departure_iata=f["origin"], arrival_iata=f["destination"],
                     flight_date=f["departure_date"]) for f in (outbound, inbound)]
    budget = cost([outbound, inbound], [dict(JAIPUR, check_out_date="2027-03-05")],
                  flight_requests=requests, trip_type="roundtrip")
    assert budget["categories"][0]["amount"] == 20200
    assert budget["estimated_total"] == 54200


def test_missing_second_stay_same_city():
    required = [JAIPUR, dict(UDAIPUR, city="Jaipur")]
    budget = cost([fare(5000)], [JAIPUR], hotel_requests=required)
    assert budget["known_subtotal"] == 44000
    assert budget["estimated_total"] is budget["is_within_budget"] is None

@pytest.mark.parametrize("checkout,days,explicit,complete", [
    ("2027-03-03", 5, False, False),
    ("2027-03-05", 5, False, True),
    ("2027-03-03", 5, True, True),
    ("2027-03-02", 2, False, True),
    (None, 5, False, False),
])
def test_single_window(checkout, days, explicit, complete):
    hotel = dict(JAIPUR, check_out_date=checkout)
    requests = [hotel] if explicit else []
    budget = _calculate_budget_breakdown("", 90000, [fare(5000)], [hotel], 2, days,
        ["Jaipur"], trip_start="2027-03-01", trip_end=f"2027-03-0{days}", hotel_requests=requests)
    assert budget["categories"][1]["amount"] == 7600
    if complete:
        assert budget["is_within_budget"] is True
    else:
        assert budget["categories"][1]["provenance"] == "partial", budget["estimated_total"]
        assert budget["estimated_total"] is budget["is_within_budget"] is None


def test_same_day_no_overnight_inference():
    budget = _calculate_budget_breakdown("", 90000, [fare(5000)], [], 2, 1,
        ["Jaipur"], trip_start="2027-03-01", trip_end="2027-03-01")
    assert budget["categories"][1]["amount"] is None
    assert budget["is_within_budget"] is None
