import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from app.core import llm, operations as ops, provider_limits as policy


@pytest.fixture
def budget(monkeypatch):
    limits = policy.Limits()
    limits.production = True
    limits.config = {name: dict(rpm=n, credits=n, cost=1)
                     for name, n in (("groq", 6), ("fli", 4), ("octotrip", 5))}
    monkeypatch.setattr(policy, "limits", limits)
    identity = ops.request.set(str(uuid4()))
    active = ops.quota_event.set(ops.Event())
    usage = policy.usage.set({"calls": 0})
    try:
        yield limits
    finally:
        policy.usage.reset(usage)
        ops.quota_event.reset(active)
        ops.request.reset(identity)


@pytest.mark.parametrize("notes", [None, "Flights only", "Flight-only", "Flights only, prefer mornings"])
def test_graph_scope_and_cost(notes, budget, caplog):
    from app.agents.coordinator_agent import CoordinatorAgent
    from app.api.v1.endpoints.trips import CreateTripRequest, trip_goal
    from app.memory.conversation_memory import ConversationMemory
    from app.schemas.tool_result import ToolResult

    form = CreateTripRequest(origin="Delhi (DEL)", destination="Bengaluru (BLR)",
                             start_date="2027-03-04", days=1, trip_type="oneway", custom_notes=notes)
    memory = ConversationMemory()
    memory.source = "explicit"
    memory.requirements = form.model_dump(mode="json", exclude={"custom_notes"})
    graph = CoordinatorAgent()
    seen = []
    def execute(task, **kwargs):
        seen.append(task.tool_name)
        budget.reserve({"search_places": "apify", "get_current_weather": "openmeteo",
                        "search_flights": "fli"}[task.tool_name])
        return ToolResult(success=True, data=[])

    proposal = json.dumps({"tasks": [
        dict(description="Search", tool_name=name, arguments=args) for name, args in
        [("search_flights", {}), ("search_places", {"city": "Bengaluru"}),
         ("get_current_weather", {"city": "Bengaluru"})]]})
    model = Mock()
    model.invoke.side_effect = lambda prompt, **kw: AIMessage(
        content="PRIVATE_INVALID" if isinstance(prompt, str) else proposal)
    graph.executor_router.execute = execute
    graph.llm_client = graph.responder.client = llm.Models("groq", [("offline", model)])
    if not notes:
        with pytest.raises(ops.QuotaExceeded):
            graph.run_full(trip_goal(form), memory=memory)
        assert {"search_places", "get_current_weather"} <= set(seen)
        assert "reason=missing_rule" in caplog.text
        assert "stage=model_quota" not in caplog.text
        assert "stage=model_usage memory=0 preferences=1 planner=1 reasoning=0 replanner=0" in caplog.text
        assert budget.spent["groq"] == 2
    else:
        result = graph.run_full(trip_goal(form), memory=memory)
        assert seen == ["search_flights"]
        purposes = [a["purpose"] for a in result["model_usage"]["attempts"]]
        assert purposes == (["preferences", "planner"] if "prefer" in notes else ["planner"])
        assert budget.spent == {"groq": len(purposes), "fli": 1}
        assert "no matches" in result["final_response"]
    assert "PRIVATE_INVALID" not in caplog.text


@pytest.mark.parametrize("age,rpm,reason", [
    (0, 6, "rpm+credits"), (61, 6, "credits"), (0, 5, "rpm"),
])
def test_process_and_rolling_limits(budget, caplog, age, rpm, reason):
    budget.config["groq"]["rpm"] = rpm
    for _ in range(rpm):
        budget.reserve("groq")
    window = budget.calls["groq"]
    for index in range(rpm):
        window[index] -= age
    model = Mock()
    with pytest.raises(ops.QuotaExceeded):
        llm.call(llm.Models("groq", [("offline", model)]), "planner", "PRIVATE")
    model.invoke.assert_not_called()
    assert f"provider=groq reason={reason}\n" in caplog.text
    assert budget.spent["groq"] == rpm and "PRIVATE" not in caplog.text


def test_model_attempt_counts_include_repairs_and_fallback(budget, caplog):
    import logging
    from app.agents.coordinator_agent import CoordinatorAgent
    graph = CoordinatorAgent()
    primary, backup = Mock(), Mock()
    primary.invoke.side_effect = [AIMessage(content="{}"), TimeoutError(), AIMessage(content='{"tasks":[]}')]
    backup.invoke.return_value = AIMessage(content="invalid")
    graph.llm_client = llm.Models("groq", [("primary", primary), ("backup", backup)])
    with caplog.at_level(logging.INFO, logger="wayfarer.diagnostics"):
        result = graph.run_full("Find flights")
    assert result["model_usage"]["logical_calls"] == 3
    assert budget.spent["groq"] == 4
    assert "preferences=1 planner=2 reasoning=0 replanner=1 recommendation=0 fallbacks=1" in caplog.text


def test_fallback_and_upstream_429(budget, caplog):
    primary, secondary, last = Mock(), Mock(), Mock()
    primary.invoke.side_effect = TimeoutError("PRIVATE")
    error = RuntimeError("PRIVATE")
    error.status_code = 429
    secondary.invoke.side_effect = error
    client = llm.Models("groq", [("a", primary), ("b", secondary), ("c", last)])
    with pytest.raises(ops.QuotaExceeded):
        llm.call(client, "planner", "PRIVATE")
    last.invoke.assert_not_called()
    assert budget.spent["groq"] == 2 and ops.quota_event.get().is_set()
    assert "provider=groq reason=upstream_429" in caplog.text and "PRIVATE" not in caplog.text


@pytest.mark.parametrize("content,expected", [
    ('```json\n{"destination":"Delhi"}\n```', "inferred"),
    ('prefix {"destination":"Delhi"}', "failed"),
    ('```json\n{"unknown":42}\n```', "failed"),
    ('{"destination":', "failed"),
    ("", "failed"),
])
def test_preference_validation_single_attempt(content, expected, budget):
    from app.agents.graph_nodes import infer
    model = Mock()
    model.invoke.return_value = AIMessage(content=content)
    assert infer("test", llm.Models("groq", [("offline", model)]))[-1] == expected
    assert budget.spent["groq"] == 1


def test_parallel_request_denial_is_local(budget):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event
    gate = Barrier(2, timeout=5)

    def run(denied):
        event = ops.quota_event.set(Event())
        plan = policy.usage.set({"calls": 0})
        try:
            budget.reserve("groq")
            if denied:
                with pytest.raises(ops.QuotaExceeded):
                    budget.reserve("openmeteo")
            gate.wait()
            if denied:
                with pytest.raises(ops.QuotaExceeded):
                    budget.reserve("fli")
            else:
                budget.reserve("fli")
            return ops.quota_event.get().is_set(), policy.usage.get()["calls"]
        finally:
            ops.quota_event.reset(event)
            policy.usage.reset(plan)

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(run, [True, False])) == [(True, 1), (False, 2)]
    assert budget.spent == {"groq": 2, "fli": 1}


def test_denial_while_waiting_for_reservation(budget, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def delayed_lock():
        ops.quota_event.get().set()
        yield

    monkeypatch.setattr(budget, "lock", delayed_lock())
    with pytest.raises(ops.QuotaExceeded):
        budget.reserve("groq")
    assert not budget.spent


@pytest.mark.parametrize("case", ["general", "denied", "found", "empty"])
def test_form_scope_and_provider_evidence(case, budget):
    from app.agents.coordinator_agent import CoordinatorAgent
    from app.api.v1.endpoints.trips import CreateTripRequest, trip_goal
    from app.memory.conversation_memory import ConversationMemory
    from app.schemas.tool_result import ToolResult
    from app.services.trip_extractor import extract_structured_trip_data

    general = case == "general"
    form = CreateTripRequest(origin="Delhi (DEL)", destination="Bengaluru (BLR)",
                             start_date="2027-03-04", days=3, trip_type="oneway",
                             max_stops="NON_STOP", custom_notes=None if general else "Flights only")
    memory = ConversationMemory()
    memory.source = "explicit"
    memory.requirements = form.model_dump(mode="json", exclude={"custom_notes"})
    graph = CoordinatorAgent()
    seen = []
    quote = dict(price=4321, provider="fli", currency="INR", stops=0, route_match=True,
                 passenger_count=1, fare_scope="all_passengers", price_source="retrieved",
                 journey_scope="one_way", direction="outbound", flight_number="TEST-42")

    def execute(task, **kwargs):
        seen.append(task.tool_name)
        if task.tool_name == "search_flights":
            if case == "denied":
                return ToolResult(success=False, error="access_denied", data=[])
            return ToolResult(success=True, data=[] if case == "empty" else [quote.copy()])
        return ToolResult(success=True, data={"temp": 22} if task.tool_name == "get_current_weather" else [])

    plan = json.dumps({"tasks": [dict(description="Search", tool_name="search_flights"),
                                 dict(description="Weather", tool_name="get_current_weather",
                                      arguments={"city": "Bengaluru"})]})
    model = Mock()
    model.invoke.side_effect = lambda prompt, **kw: AIMessage(content="{}" if isinstance(prompt, str) else plan)
    graph.llm_client = llm.Models("groq", [("offline", model)])
    graph.executor_router.execute = execute
    goal = trip_goal(form)
    result = graph.run_full(goal, memory=memory)
    if general:
        assert sorted(seen) == ["get_current_weather", "search_flights", "search_hotels", "search_places"]
        return
    assert seen == ["search_flights"] and model.invoke.call_count == 1
    data = extract_structured_trip_data(goal, result["final_response"], result["execution_plan"], form=form)
    assert data["flights"] == ([dict(quote, freshness="unknown")] if case == "found" else [])
    assert data["status"] == {"denied": "provider_failure", "empty": "no_matches", "found": "complete"}[case]
    assert not any(data[k] for k in ("hotels", "weather", "attractions", "return_flights"))
