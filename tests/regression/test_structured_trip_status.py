from types import SimpleNamespace
from unittest.mock import Mock
import httpx
import pytest
from app.services.trip_extractor import extract_structured_trip_data
from app.services.currency_service import CurrencyService
from app.tools.places import _normalize_apify_attractions, format_places_cli_table


@pytest.mark.parametrize("state,success,data,status", [
    ("failed", True, [{"name": "Inn"}], "provider_failure"),
    ("completed", False, [{"name": "Inn"}], "provider_failure"),
    ("completed", True, [], "no_matches"),
    ("completed", True, [{"name": "Inn"}], "complete"),
])
def test_status(state, success, data, status):
    task = SimpleNamespace(tool_name="search_hotels", status=state, error=None,
                           result={"success": success, "data": data})
    result = extract_structured_trip_data("Paris for 5 adults, 1 child, 1 infant", "Overview",
                                         SimpleNamespace(tasks={1: task}))
    assert result["hotels"] == (data if status == "complete" else [])
    assert result["status"] == status
    assert result["travelers"]["count"] == 7
    assert result["occupancy"]["recommended_rooms"] == 3


def test_ratings():
    rows = _normalize_apify_attractions({"places": [{"name": "Park", "stars": 5},
        {"name": "Lake", "rating": 4.2, "reviewsCount": 35}]}, "Test")
    assert rows[0]["rating"] == 4.2 and rows[0]["reviews"] == 35
    assert rows[1]["rating"] is None
    assert "5.0" not in format_places_cli_table(rows, "Test")


@pytest.mark.parametrize("amount,code", [(0,"INR"), (-1,"USD"), (float("nan"),"USD"),
                                           (float("inf"),"USD"), (1,"XYZ"), (2,"ZZ")])
def test_input(monkeypatch, amount, code):
    get = Mock(side_effect=AssertionError("invalid request"))
    monkeypatch.setattr(httpx.Client, "get", get)
    with pytest.raises(ValueError):
        CurrencyService().convert_currency(amount, code, code)
    get.assert_not_called()


def test_reference(monkeypatch):
    get = Mock(return_value=httpx.Response(200, json={"amount": 25, "base":"USD",
        "rates":{"INR":2000}, "date":"2026-01-02"}, request=httpx.Request("GET","https://example.invalid")))
    monkeypatch.setattr(httpx.Client,"get",get)
    res = CurrencyService().convert_currency(25, "usd", "INR")
    assert res["amount"] == 25 and res["exchange_rate"] == 80
    assert res["date"] == "2026-01-02" and res["provider"] == "Frankfurter"
    get.assert_called_once()

def test_form_currency_and_passengers():
    from app.api.v1.endpoints.trips import CreateTripRequest, trip_goal
    form = CreateTripRequest(destination="Paris, France", origin="Delhi", adults=5, children=1,
                             infants=1, budget=1250.25, currency="USD", days=3, trip_type="oneway")
    data = extract_structured_trip_data(trip_goal(form), "Narrative", form=form)
    assert data["destinations"] == ["Paris, France"]
    assert data["occupancy"]["recommended_rooms"] == 3 and data["travelers"]["count"] == 7
    assert data["budget"]["user_budget"] == 1250.25 and data["budget"]["currency"] == "USD"
    assert data["itinerary"][0]["activities"][0]["title"].startswith("Arrival from Delhi")
    assert data["trip_type"] == "oneway"


def test_response_provenance():
    from app.agents.response_agent import ResponseAgent
    from app.schemas.tool_result import ToolResult
    import json
    task = SimpleNamespace(tool_name="search_places", description="sights", status="completed", error=None,
                           result=ToolResult(success=True, data=[dict(name="Museum",fame_score=99)]))
    plan = SimpleNamespace(tasks={1:task})
    summary = json.loads(ResponseAgent._build_execution_summary(None, plan))
    assert summary[0]["result"][0]["rating"] is None
    task.status = "failed"
    assert "Museum" not in ResponseAgent._build_execution_summary(None, plan)
