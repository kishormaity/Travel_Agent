"""Production policy with local fixtures only."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, timedelta
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.core import llm, operations as ops, provider_limits as policy
from app.core.config import settings
from app.schemas.tool_result import ToolResult
from trip_form_fixture import trip_form


@pytest.fixture
def rules(monkeypatch):
    limits = policy.Limits()
    limits.production = True
    limits.config = {name: dict(rpm=6, credits=6, cost=1) for name in ("groq", "openmeteo")}
    monkeypatch.setattr(policy, "limits", limits)
    token = policy.usage.set(policy.plan_budget("Plan a complete trip"))
    flag = ops.quota_event.set(ops.Event())
    try:
        yield limits
    finally:
        policy.usage.reset(token)
        ops.quota_event.reset(flag)


@pytest.mark.parametrize("reason", ["missing_rule", "missing_key", "credits", "rpm", "upstream_429"])
def test_optional_limit_shared_only_within_one_plan(rules, monkeypatch, reason):
    if reason != "missing_rule":
        rules.config["geoapify"] = dict(rpm=1 if reason == "rpm" else 6, cost=1, credits=1 if reason == "credits" else 6)
    monkeypatch.setattr(settings, "geoapify_api_key", None if reason == "missing_key" else "fixture")
    if reason in ("credits", "rpm", "upstream_429"):
        rules.reserve("geoapify")
    if reason == "upstream_429":
        with pytest.raises(ops.QuotaExceeded):
            policy.check_response(httpx.Response(429), "geoapify")
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(copy_context().run, rules.reserve, "geoapify") for _ in range(8)]
        assert all(isinstance(job.exception(), ops.QuotaExceeded) for job in jobs)
    rules.reserve("openmeteo")
    assert policy.usage.get()["blocked"] == {"geoapify": policy.category(reason)}
    assert not ops.quota_event.get().is_set()
    assert rules.spent.get("geoapify", 0) == (0 if reason.startswith("missing") else 1)
    assert not policy.plan_budget("complete trip")["blocked"]


@pytest.mark.parametrize("case", ["plan", "model", "single"])
def test_required_and_global_limits_still_stop(rules, case):
    if case == "single":
        policy.usage.set(policy.plan_budget("weather only"))
    if case == "plan":
        rules.maximum = 1
        rules.reserve("groq")
    if case == "model":
        rules.config.pop("groq")
    with pytest.raises(ops.QuotaExceeded):
        rules.reserve({"model": "groq", "plan": "openmeteo", "single": "geoapify"}[case])
    assert ops.quota_event.get().is_set()
    with pytest.raises(ops.QuotaExceeded):
        rules.reserve("openmeteo")


def test_archive_denial_keeps_obtained_forecast(rules, monkeypatch):
    from app.services.weather_service import WeatherService
    weather = WeatherService()
    monkeypatch.setattr(weather, "_get_coordinates_and_location", lambda _: (1, 2, "Test", "", ""))
    start = date.today() + timedelta(days=15)
    forecast = httpx.Response(200, request=httpx.Request("GET", "https://example.invalid"),
                              json={"daily":{"time":[start.isoformat()], "temperature_2m_max":[23]}})
    calls = Mock(side_effect=[forecast, httpx.Response(429)])
    monkeypatch.setattr(httpx.Client, "get", calls)
    result = weather.get_weather_forecast("Test", start.isoformat(), days=2)
    assert result["daily_forecast"][0]["temp_max_c"] == 23
    assert result["daily_forecast"][1]["data_type"] == "unavailable"
    assert calls.call_count == 2
    assert policy.usage.get()["blocked"] == {"openmeteo":"provider_rate_limit"}


def test_partial_results_require_more_than_provider_metadata():
    from app.services.orchestration import has_travel_results
    for section, facts in {
        "flights": {"origin":"AAA", "destination":"BBB", "flight_number":"fixture"},
        "hotels": {"property_name":"fixture"},
        "attractions": {"name":"fixture"},
        "routes": {"origin":"A", "destination":"B", "duration_minutes":15},
        "weather": {"temperature_c":0},
    }.items():
        assert not has_travel_results({section:[{"provider":"fixture"}], "itinerary":[{"day":1}]})
        assert has_travel_results({section:[facts]})


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", [True, False])
async def test_configured_apify_without_rule_never_dispatches(rules, monkeypatch, cached):
    from app.mcp.remote.manager import RemoteMCPClientManager
    monkeypatch.setattr(settings, "apify_api_token", "fixture")
    name = "apify_happitap_city_tourism_attractions_finder"
    tool = Mock(args_schema={"type":"object"}, ainvoke=AsyncMock())
    tool.name = name
    manager = object.__new__(RemoteMCPClientManager)
    manager._init_state()
    manager._tools_cache = {name: tool} if cached else {}
    result = await manager.aexecute_tool("destination_agent", name, {})
    assert not result["success"]
    tool.ainvoke.assert_not_called()
    assert policy.usage.get()["blocked"] == {"apify":"provider_configuration"}
    assert not ops.quota_event.get().is_set()
    assert rules.spent == {}
    rules.reserve("openmeteo")


@pytest.mark.parametrize("available", [True, False, pytest.param(None, id="metadata-only")])
def test_real_graph_retains_independent_results(rules, isolated_database, monkeypatch, available):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: False)
    model = Mock()
    model.invoke.return_value = AIMessage(content='{"tasks":[{"description":"Weather","tool_name":"get_current_weather","arguments":{}}]}')

    def execute(task, **kwargs):
        if task.tool_name == "search_places":
            ops.travel_attempt("geoapify")
            pytest.fail("missing rule dispatched")
        if task.tool_name == "get_current_weather":
            ops.travel_attempt("openmeteo")
            daily = [{"date":task.arguments["start_date"], "data_type":"forecast", "temp_min_c":0}]
            return ToolResult(success=True, data={"city":"Jaipur", "provider":"fixture",
                "data_type":"unavailable" if available is False else "forecast",
                "daily_forecast":daily if available else []})
        return ToolResult(success=True, data=[])

    with TestClient(main.app) as client:
        graph = client.app.state.service.coordinator
        graph.llm_client = llm.Models("groq", [("offline", model)])
        graph.executor_router.execute = Mock(side_effect=execute)
        headers = {"Authorization": "Bearer " + client.post("/api/v1/session").json()["token"]}
        path = "/api/v1/trips"
        result = client.post(path, json=trip_form("Jaipur"), headers=headers)
        assert model.invoke.call_count == 1
        assert rules.spent == {"groq":1, "openmeteo":1}
        if not available:
            assert result.status_code == 429
            assert result.json()["reason"] == "provider_configuration"
            assert client.get(path, headers=headers).json() == []
            return
        assert result.status_code == 200
        body = result.json()
        data = body["structured_data"]
        assert body["status"] == data["status"] == "partial"
        assert data["weather"][0]["provider"] == "fixture"
        assert data["weather"][0]["daily_forecast"][0]["temp_min_c"] == 0
        assert not data["flights"] and not data["attractions"]
        assert data["provider_issues"] == [{"provider":"geoapify","reason":"provider_configuration"}]
        assert client.get(path + "/" + body["trip_id"], headers=headers).json() == body
