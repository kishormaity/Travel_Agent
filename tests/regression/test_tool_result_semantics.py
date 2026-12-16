from unittest.mock import Mock

import httpx
from app.agents.execution_subgraph import execute_task_subgraph
from app.agents.retry_policy import RetryPolicy
import pytest
from app.agents.execution_subgraph import run_executor_node
from app.schemas.planner.task import TaskStatus
from app.schemas.tool_result import ToolResult


def test_tool_result_success_with_data(make_task):
    class FakeRouter:
        def execute(self, task, user_request=None):
            return ToolResult(success=True, data=[{"flight": "6E-201"}])

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter()}})
    assert res["task"].status == TaskStatus.COMPLETED
    assert res["task"].result.data == [{"flight": "6E-201"}]


def test_tool_result_valid_empty_search(make_task):
    class FakeRouter:
        def execute(self, task, user_request=None):
            return ToolResult(success=True, data=[])

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter()}})
    assert res["task"].status == TaskStatus.COMPLETED
    assert res["task"].result.data == []


def test_tool_result_failure_permanent_metadata(make_task):
    class FakeRouter:
        def execute(self, task, user_request=None):
            return ToolResult(success=False, error="Invalid city", data=[], metadata={"retryable": False, "status_code": 401})

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter()}})
    assert res["task"].status == TaskStatus.FAILED
    assert res["task"].error == "Invalid city"
    assert res["executor_result"].retryable is False


@pytest.mark.parametrize("meta", [{"retryable": True}, {"status_code": 429}, {"status_code": 503}])
def test_tool_result_failure_retryable_metadata(make_task, meta):
    class FakeRouter:
        def execute(self, task, user_request=None):
            return ToolResult(success=False, error="Transient error", data=[], metadata=meta)

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter()}})
    assert res["task"].status == TaskStatus.RUNNING
    assert res["executor_result"].retryable is True


def test_raised_timeout_triggers_retry_state(make_task):
    class FakeRouter:
        def execute(self, task, user_request=None):
            raise TimeoutError("Connection timed out")

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter()}})
    assert res["task"].status == TaskStatus.RUNNING
    assert res["executor_result"].retryable is True


def test_progress_callback_error_does_not_reexecute_tool(make_task):
    calls = 0
    class FakeRouter:
        def execute(self, task, user_request=None):
            nonlocal calls
            calls += 1
            return ToolResult(success=True, data=[{"ok": True}])

    def bad_cb(evt):
        raise RuntimeError("UI callback failed")

    res = run_executor_node({"task": make_task(1, "search_flights"), "attempt": 1}, {"configurable": {"executor_router": FakeRouter(), "on_progress": bad_cb}})
    assert calls == 1
    assert res["task"].status == TaskStatus.COMPLETED


@pytest.mark.parametrize("meta,retry", [
    ({}, False), ({"status_code": 401}, False), ({"retryable": False}, False),
    ({"retryable": False, "status_code": 503}, False),
    ({"retryable": True, "status_code": 401}, False),
    ({"retryable": "false"}, False), ({"status_code": 501}, True),
    ({"retryable": True}, True), ({"status_code": 429}, True), ({"status_code": 503}, True),
])
def test_retry_budget(make_task, meta, retry):
    router = Mock()
    router.execute.return_value = ToolResult(success=False, error="provider failed", metadata=meta)
    policy = RetryPolicy(max_attempts=3, initial_delay=0, jitter_min=0, jitter_max=0)
    res = execute_task_subgraph.invoke({"task": make_task(1)}, {"configurable": {
        "executor_router": router, "retry_policy": policy}})
    assert router.execute.call_count == res["attempt"] == (3 if retry else 1)
    assert res["task"].status == TaskStatus.FAILED
    assert res["task"].error == res["pipeline_result"].error == "provider failed"
    assert res["task"].retry_count == res["attempt"] - 1


@pytest.mark.parametrize("bad", [None, "bad", {}, {"success": False, "error": "denied"},
                                 ToolResult(success=True), ToolResult(success=True, data="bad")])
def test_malformed_output(make_task, bad):
    router = Mock()
    router.execute.return_value = bad
    res = run_executor_node({"task": make_task(1, "search_flights")},
                            {"configurable": {"executor_router": router}})
    assert res["task"].status == TaskStatus.FAILED
    assert res["task"].error
    if isinstance(bad, dict) and bad:
        assert "denied" in res["task"].error


def test_retry_then_success_with_broken_callback(make_task):
    router = Mock()
    router.execute.side_effect = [TimeoutError("slow"), ToolResult(success=True, data=[])]
    callback = Mock(side_effect=TimeoutError("callback"))
    policy = RetryPolicy(initial_delay=0, jitter_min=0, jitter_max=0)
    res = execute_task_subgraph.invoke({"task": make_task(1, "search_flights")}, {"configurable": {
        "executor_router": router, "retry_policy": policy, "on_progress": callback}})
    assert res["task"].status == TaskStatus.COMPLETED
    assert router.execute.call_count == 2 and callback.call_count == 3
    assert res["task"].retry_count == 1 and res["task"].failure_type is None


@pytest.mark.parametrize("dates", [{}, {"return_date": "2027-01-15"}])
def test_flight_failure_is_not_empty(monkeypatch, dates):
    from app.tools import flights
    from app.agents.flight.agent import FlightAgent
    agent = FlightAgent()
    agent.execute = Mock(return_value=Mock(success=False, flights=[], data={}, summary="", error="down"))
    monkeypatch.setattr(flights, "_flight_agent", agent)
    result = flights.search_flights.invoke(dict(departure_iata="CCU", arrival_iata="BLR",
                                                flight_date="2027-01-10", **dates))
    assert not result.success and "down" in result.error


def test_weather_timeout_preserves_retry_signal(monkeypatch, make_task):
    from app.tools import weather
    monkeypatch.setattr(weather._weather_service, "get_weather_forecast",
                        Mock(side_effect=httpx.ReadTimeout("slow")))
    router = Mock()
    router.execute.return_value = weather.get_current_weather.invoke({"city": "Jaipur"})
    res = run_executor_node({"task": make_task(1)}, {"configurable": {"executor_router": router}})
    assert res["executor_result"].retryable and res["task"].error == "slow"


@pytest.mark.parametrize("name,args,code", [
    ("get_route", dict(origin="Kochi", destination="Munnar"), 503),
    ("get_route", dict(origin="Kochi", destination="Munnar"), 401),
    ("convert_currency", dict(amount=1, from_currency="USD", to_currency="INR"), 429),
    ("search_hotels", dict(city="Synthetic City"), 503),
    ("search_places", dict(city="Kochi"), 200),
])
def test_http_failure_through_registry(monkeypatch, make_task, name, args, code):
    from app.agents.executor_router import ExecutorRouter
    response = httpx.Response(code, request=httpx.Request("GET", "https://example.invalid"),
                              json={"message": "provider down"} if code != 200 else {"features": "broken"})
    get = Mock(return_value=response)
    monkeypatch.setattr(httpx.Client, "get", get)
    res = run_executor_node({"task": make_task(1, name, args)},
                            {"configurable": {"executor_router": ExecutorRouter()}})
    get.assert_called_once()
    retry = code in (429, 503)
    assert not res["pipeline_result"].success and res["task"].error
    assert res["pipeline_result"].retryable is retry
    assert res["task"].status == (TaskStatus.RUNNING if retry else TaskStatus.FAILED)
