"""Flight pipeline regressions. No MCP process, discovery or network calls."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.agents.flight import agent
from app.services.trip_extractor import extract_structured_trip_data
from app.tools import flights


@pytest.fixture
def provider(monkeypatch):
    manager = Mock()
    manager._tools_cache = {"fli_search_flights": object(), "flight_octotrip_search": object()}
    monkeypatch.setattr(agent, "_ensure_fli_running", lambda: False)
    monkeypatch.setattr(agent, "remote_mcp_manager", manager)
    monkeypatch.setattr(flights, "_flight_agent", agent.FlightAgent())
    return manager.execute_tool


def response(**payload):
    return {"success": True, "data": [{"type": "text", "text": json.dumps(payload)}]}


def search(**kwargs):
    return flights.search_flights.invoke(dict(
        departure_iata="DEL", arrival_iata="JAI", flight_date="2030-01-01", **kwargs
    ))


def extract(result):
    plan = SimpleNamespace(tasks={1: SimpleNamespace(tool_name="search_flights", result=result)})
    return extract_structured_trip_data("Delhi to Jaipur", "", plan)


def offer(origin="DEL", destination="JAI", **changes):
    return {"price": 100, "legs": [{"airline": "Fixture", "departure_airport": origin, "arrival_airport": destination,
                                    "cabin": "ECONOMY"}], **changes}


def test_embedded_failure_uses_only_authorized_fallback(provider):
    row = {"price": 100, "trip_class": "ECONOMY", "outbound": {
        "departure": "DEL", "arrival": "JAI",
        "legs": [{"departure": "DEL", "arrival": "JAI", "carrier": "Fixture"}]}}
    provider.side_effect = [response(success=False, flights=[], error="private detail"), response(results=[row])]
    result = search(children=1)
    assert [call.kwargs["tool_name"] for call in provider.call_args_list] == [
        "fli_search_flights", "flight_octotrip_search"]
    assert all(call.kwargs["arguments"]["children"] == 1 for call in provider.call_args_list)
    assert result.success and len(result.data) == 1
    assert result.data[0]["passenger_count"] == 2
    assert "private detail" not in str(result.metadata)
    assert result.metadata["legs"]["outbound"]["attempts"][0]["status"] == "ERROR"


@pytest.mark.parametrize("payload,status", [
    (response(success=True, flights=[]), "NOT_FOUND"),
    (response(success=False, error_type="rate_limit", flights=[]), "ERROR"),
    (response(success=False, error="HTTP 403"), "ERROR"),
])
def test_no_retry_or_fallback_on_empty_or_denied(provider, payload, status):
    provider.return_value = payload
    result = search(children=1)
    assert provider.call_count == 1
    assert result.success == (status == "NOT_FOUND")
    assert extract(result.model_dump())["flight_outcomes"]["outbound"]["status"] == status


@pytest.mark.parametrize("item,reason", [
    (offer(price=0), "price"), (offer(stops=2), "stops"), (offer(children=0), "passengers"),
    (offer(cabin_class="BUSINESS"), "cabin"), (offer(destination="BLR"), "route"),
    ({"legs": [None]}, "normalization"),
])
def test_rejections_survive_extraction(provider, item, reason):
    provider.side_effect = [response(flights=[item]), response(results=[])]
    data = extract(search(children=1, max_stops="NON_STOP"))
    assert data["flights"] == []
    leg = data["flight_outcomes"]["outbound"]
    assert leg["status"] == ("ERROR" if reason == "normalization" else "FILTERED")
    assert reason in leg["attempts"][0]["reasons"]


@pytest.mark.parametrize("failed", ["outbound", "return"])
def test_leg_failure_preserves_other_direction(provider, failed):
    errors = [response(success=False, error="parse error"), response(success=False, error="unavailable")]
    provider.side_effect = (errors + [response(flights=[offer("JAI", "DEL")])] if failed == "outbound"
                            else [response(flights=[offer()])] + errors)
    result = search(return_date="2030-01-09")
    assert result.success and result.metadata["status"] == "PARTIAL"
    data = extract(result)
    assert data["trip_type"] == "roundtrip"
    assert len(data["flights"]) == 1
    assert data["flights"][0]["direction"] != failed
    assert data["flight_outcomes"][failed]["status"] == "ERROR"


def test_denial_stops_the_remaining_search(provider):
    provider.return_value = response(success=False, error="HTTP 429", flights=[])
    result = search(return_date="2030-01-09")
    assert provider.call_count == 1
    assert not result.success
    assert result.metadata["legs"]["return"]["reasons"] == ["quota"]


def test_sparse_passengers_never_substitute_adult_only(provider):
    provider.side_effect = [
        response(success=True, flights=[], note="No itineraries for this passenger mix."),
        response(results=[]),
    ]
    result = search(children=1)
    assert not result.success
    assert [call.kwargs["arguments"]["children"] for call in provider.call_args_list] == [1, 1]


@pytest.mark.parametrize("change,reason", [
    ({"price": 0}, "price"), ({"trip_class": "BUSINESS"}, "cabin"),
    ({"stops": 1}, "stops"), ({"children": 0}, "passengers"),
])
def test_fallback_constraints(provider, change, reason):
    row = {"price": 100, "trip_class": "ECONOMY", "outbound": {
        "departure": "DEL", "arrival": "JAI",
        "legs": [{"departure": "DEL", "arrival": "JAI", "carrier": "Fixture"}]}, **change}
    provider.side_effect = [response(success=False), response(results=[row])]
    result = search(children=1, max_stops="NON_STOP")
    assert not result.data
    assert reason in result.metadata["legs"]["outbound"]["attempts"][-1]["reasons"]
