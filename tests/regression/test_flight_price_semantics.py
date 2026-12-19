from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.agents.flight.agent import FlightAgent
from app.agents.flight.normalizer import normalize_fli_flight, normalize_octotrip_flight, resolve_fli_airport_code
from app.mcp.remote import remote_mcp_manager
from app.services.maps_service import MapsService
from app.services.trip_extractor import extract_structured_trip_data
from app.services.request_normalizer import resolve_airport_code
from app.schemas.tool_result import ToolResult
from app.tools import flights


def leg(a, b):
    return dict(departure_airport=a, arrival_airport=b, airline="Test", airline_code="XY", duration=45)


def test_fli_no_inferences():
    row = normalize_fli_flight({"legs":[leg("DEL","JAI")]}, "DEL", "JAI", adults=3)
    assert row.price is row.currency is row.booking_url is None
    assert row.flight_number is None and row.price_verification_timestamp is None
    assert row.fare_scope == "unknown" and row.price_source == "unavailable"


def test_fli_route():
    row = normalize_fli_flight({"legs":[leg("DEL","JAI")]}, "DEL", "BLR")
    assert not row.route_match
    assert not resolve_fli_airport_code("Unmapped airfield")


def test_fli_combined():
    row = normalize_fli_flight({"legs":[leg("DEL","JAI"), leg("JAI","DEL")], "price":9000,
        "currency":"INR"}, "DEL", "JAI", adults=3, is_round_trip_requested=True)
    assert row.journey_scope == "round_trip" and row.total_round_trip_price == 9000
    assert row.fare_scope == "unknown" and row.price_source == "retrieved"


def test_octotrip_no_inferences():
    row = normalize_octotrip_flight({"total_price":250, "baggage":"15 kg included"}, "DEL", "LHR", adults=2)
    assert row.price == 250 and row.fare_scope == "unknown"
    assert row.currency is row.price_verification_timestamp is row.booking_url is None
    assert "7 kg" not in (row.cabin_baggage or "")


@pytest.mark.parametrize("outbound,inbound,status", [(True,False,"partial"), (False,True,"partial"),
                                                      (True,True,"complete"), (None,None,"no_matches")])
def test_separate_legs(monkeypatch, outbound, inbound, status):
    def result(exists):
        return SimpleNamespace(success=exists is not False, data={}, error="offline" if exists is False else None,
                               flights=[dict(price=None, currency="INR")] if exists else [], summary="")
    agent = FlightAgent()
    agent.execute = Mock(side_effect=[result(outbound), result(inbound)])
    monkeypatch.setattr(flights,"_flight_agent",agent)
    res = flights.search_flights.invoke(dict(departure_iata="DEL", arrival_iata="JAI",
                                       flight_date="2027-01-01", return_date="2027-01-02"))
    assert res.success and agent.execute.call_count == 2
    assert all(not r["is_round_trip"] and not r.get("is_lowest_price") for r in res.data)
    task = SimpleNamespace(status="completed", tool_name="search_flights", result=res, error=None)
    data = extract_structured_trip_data("round trip", "Generated", SimpleNamespace(tasks={1:task}))
    assert data["status"] == status
    assert bool(data["outbound_flights"]) == bool(outbound)
    assert bool(data["return_flights"]) == bool(inbound)


def test_successful_empty_octotrip(monkeypatch):
    monkeypatch.setattr(remote_mcp_manager,"execute_tool",Mock(return_value={"success":True, "data":[]}))
    result = FlightAgent().execute(departure_iata="DEL",arrival_iata="JAI",flight_date="2027-02-03")
    assert result.success and result.flights == []


def test_location_identity():
    assert resolve_airport_code("GOA") == "GOA"
    assert resolve_airport_code("Goa") == "GOI"
    assert resolve_airport_code("London (LGW)") == "LGW"
    assert resolve_airport_code("Kochi, Japan") != "COK"
    assert resolve_airport_code("Paris") == "CDG"


def test_impossible_short_route(monkeypatch):
    res = httpx.Response(200, request=httpx.Request("GET","https://example.invalid"),
                         json={"features":[{"properties":{"distance":20,"time":10}}]})
    monkeypatch.setattr(httpx.Client, "get", Mock(return_value=res))
    assert MapsService().get_route("Kochi","Munnar")["status"] == "no_route_found"


def test_only_reasoning():
    task = SimpleNamespace(status="completed", tool_name="llm_reasoning", error=None, result="suggestion")
    assert extract_structured_trip_data("Goa", "Narrative", SimpleNamespace(tasks={1:task}))["status"] == "estimated"


def test_partial_weather():
    result = ToolResult(success=True, data={"data_type":"unavailable","daily_forecast":[]})
    task = SimpleNamespace(status="completed", tool_name="get_current_weather", error=None, result=result)
    assert extract_structured_trip_data("Goa", "Narrative", SimpleNamespace(tasks={1:task}))["status"] == "no_matches"

def test_nested_provider_failure(monkeypatch):
    monkeypatch.setattr(remote_mcp_manager,"_tools_cache",{"fli_search_flights":object()})
    execute = Mock(return_value={"success":True,"data":{"success":False,"error":"Unavailable","flights":[]}})
    monkeypatch.setattr(remote_mcp_manager,"execute_tool",execute)
    result = FlightAgent().execute(departure_iata="DEL",arrival_iata="JAI",flight_date="2027-02-03")
    assert not result.success
    assert execute.call_count >= 2


def test_deterministic_tie():
    from app.agents.flight.normalizer import rank_flight_offers
    a, b = [normalize_fli_flight(dict(price=5000, currency="INR", legs=[dict(leg("DEL","JAI"),flight_number=n)]),
                                "DEL","JAI") for n in ("11", "12")]
    for group in rank_flight_offers([a,b,a]).values():
        assert group == [a,b]


def test_separate_format():
    from app.agents.response_agent import format_flight_results_for_response
    rows = [dict(direction="outbound", round_trip_requested=True)] * 6 + [dict(direction="return")]
    options = format_flight_results_for_response(rows)["flight_options"]
    assert any(o["direction"] == "return" for o in options)

def test_calendar_scope(monkeypatch):
    monkeypatch.setattr(remote_mcp_manager, "ensure_initialized", lambda: None)
    monkeypatch.setattr(remote_mcp_manager, "execute_tool", Mock(return_value={"success":True,
        "data":{"dates":[dict(date="2027-03-01", price=800), dict(date="2027-03-02",price=0)]}}))
    result = FlightAgent().search_dates("DEL","JAI","2027-03-01","2027-03-02",is_round_trip=True)
    first, second = result["dates"]
    assert first["fare_scope"] == "unknown" and first["journey_scope"] == "round_trip"
    assert first["price_source"] == "retrieved" and first["currency"] is None
    assert second["price"] is None and second["price_source"] == "unavailable"
