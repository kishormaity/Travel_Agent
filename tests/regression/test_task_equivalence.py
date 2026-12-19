import json
from unittest.mock import patch

import pytest

from app.agents import planner_subgraph as planner
from app.registry.tool_registry import AVAILABLE_TOOLS
from app.schemas.flight import NormalizedFlightOffer
from app.schemas.planner.execution_plan import ExecutionPlan
from app.schemas.planner.task import TaskStatus
from app.schemas.tool_result import ToolResult

FLIGHT = dict(departure_iata="CCU", arrival_iata="BLR", flight_date="2027-01-10", adults=1)
OFFER = NormalizedFlightOffer(airline="Test Air", origin="CCU", destination="BLR",
                              departure_time="08:00", arrival_time="10:00", price=5000).model_dump()
CASES = {
    "search_flights": (FLIGHT, dict(
        departure_iata="DEL", arrival_iata="BOM", flight_date="2027-01-11",
        return_date="2027-01-15", adults=2, children=1, infants=1, trip_class="J",
        cabin_class="BUSINESS", currency="USD", max_stops="NON_STOP")),
    "search_hotels": (dict(city="Goa"), dict(
        city="Jaipur", check_in_date="2027-01-10", check_out_date="2027-01-12",
        adults=4, rooms=2, limit=3)),
    "convert_currency": (dict(amount=2, from_currency="USD", to_currency="INR"),
                         dict(amount=3, from_currency="EUR", to_currency="GBP")),
    "get_route": (dict(origin="A", destination="B"), dict(origin="C", destination="D", mode="walk")),
    "get_current_weather": (dict(city="Goa"), dict(city="Delhi", start_date="2027-01-10",
                                                   end_date="2027-01-12", days=3)),
    "search_places": (dict(city="Goa"), dict(city="Delhi", category="museum", limit=3)),
}


def reconcile(make_task, config, name, old, new, result, deps=None):
    task = make_task(1, name, old, status=TaskStatus.COMPLETED)
    task.result = result
    plan = ExecutionPlan(tasks={1: task}, request_id="same")
    proposed = dict(description="Repeat", tool_name=name, arguments=new, depends_on=deps or [])
    with patch.object(planner, "_is_task_equivalent", wraps=planner._is_task_equivalent) as compare:
        output = planner.parse_and_map_node({
            "execution_plan": plan, "replan_count": 1,
            "llm_response": json.dumps({"tasks": [proposed]})}, config)
    assert output["validation_result"].valid
    return output["execution_plan"], compare


def test_identical_flight_task_reused_during_replan(make_task, mock_runnable_config):
    result = ToolResult(success=True, data=[OFFER])
    plan, compare = reconcile(make_task, mock_runnable_config, "search_flights", FLIGHT, FLIGHT, result)
    compare.assert_called_once()
    assert list(plan.tasks) == [1] and plan.tasks[1].status == TaskStatus.COMPLETED
    assert plan.tasks[1].result == result


def test_changed_passenger_count_prevents_reuse(make_task, mock_runnable_config):
    result = ToolResult(success=True, data=[OFFER])
    plan, compare = reconcile(make_task, mock_runnable_config, "search_flights", FLIGHT,
                              dict(FLIGHT, adults=2), result)
    compare.assert_called_once()
    assert len(plan.tasks) == 2
    assert plan.tasks[2].status == TaskStatus.PENDING


@pytest.mark.parametrize("name,key", [(n, k) for n, (_, changes) in CASES.items() for k in changes])
def test_each_input_affects_reuse(name, key, make_task, mock_runnable_config):
    old, changes = CASES[name]
    schema = AVAILABLE_TOOLS[name].args_schema
    assert key in schema.model_fields
    new = {**old, key: changes[key]}
    schema.model_validate(new)
    data = [OFFER] if name == "search_flights" else [] if name.startswith("search_") else {"value": 1}
    result = ToolResult(success=True, data=data)
    for args, same in [(old, True), (new, False)]:
        plan, compare = reconcile(make_task, mock_runnable_config, name, old, args, result)
        compare.assert_called_once_with(name, old, name, args)
        assert planner._is_task_equivalent(name, old, name, args) is same
        assert plan.tasks[1].result == result
        assert (len(plan.tasks) == 1) is same
        if not same:
            assert plan.tasks[2].status == TaskStatus.PENDING
    assert plan.request_id == "same"


@pytest.mark.parametrize("bad", [None, "bad", {"success": False}, ToolResult(success=False, data=[]),
                                 ToolResult(success=True), ToolResult(success=True, data="bad"),
                                 ToolResult(success=True, data=[None])])
def test_unusable_result(make_task, mock_runnable_config, bad):
    plan, _ = reconcile(make_task, mock_runnable_config, "search_flights", FLIGHT, FLIGHT, bad)
    assert plan.tasks[2].status == TaskStatus.PENDING


def test_dependencies_prevent_unsafe_reuse(make_task, mock_runnable_config):
    plan, _ = reconcile(make_task, mock_runnable_config, "search_flights", FLIGHT, FLIGHT,
                        ToolResult(success=True, data=[]), [1])
    assert plan.tasks[2].depends_on == [1]


def test_defaults_and_unknowns():
    same = planner._is_task_equivalent
    assert same("get_route", {"origin": "A", "destination": "B"},
                "get_route", {"origin": "A", "destination": "B", "mode": "drive"})
    assert not same("search_flights", FLIGHT, "search_hotels", FLIGHT)
    assert not same("search_flights", FLIGHT, "search_flights", dict(FLIGHT, unknown=True))


def test_replan_dependency_after_reuse(make_task, mock_runnable_config):
    old = make_task(1, "search_flights", FLIGHT, status=TaskStatus.COMPLETED)
    old.result = ToolResult(success=True, data=[])
    tasks = [
        dict(description="Repeat", tool_name="search_flights", arguments=FLIGHT),
        dict(description="Hotel", tool_name="search_hotels", arguments={"city": "Goa"}, depends_on=[2]),
        dict(description="Places", tool_name="search_places", arguments={"city": "Goa"}, depends_on=[3]),
    ]
    res = planner.parse_and_map_node({"execution_plan": ExecutionPlan(tasks={1: old}),
                                      "llm_response": json.dumps({"tasks": tasks}),
                                      "replan_count": 1}, mock_runnable_config)
    mapped = res["execution_plan"].tasks
    assert len(mapped) == 3
    assert mapped[2].depends_on == [1] and mapped[3].depends_on == [2]
