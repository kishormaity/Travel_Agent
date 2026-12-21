"""Offline contract, graph and authenticated end-to-end checks."""
import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from app.api.v1.endpoints.trips import TripFormRequest, trip_goal
from app.core import llm, operations as ops, provider_limits
from app.memory.conversation_memory import ConversationMemory
from app.schemas.tool_result import ToolResult
from trip_form_fixture import trip_form


def test_frontend_airports_match_backend():
    from app.services.request_normalizer import CITY_TO_AIRPORT, KNOWN_AIRPORTS
    data = json.loads(Path("frontend/src/lib/airports.json").read_text())
    assert data["cities"] == CITY_TO_AIRPORT
    assert {k: tuple(v) for k, v in data["airports"].items()} == KNOWN_AIRPORTS


def invalid_forms():
    for field in ("origin", "destination", "start_date", "trip_type", "adults", "children",
                  "infants", "travelers", "max_stops", "cabin_class", "budget"):
        missing = trip_form()
        del missing[field]
        yield missing
    for changes in [
        dict(origin="Unknown"), dict(destination="XYZ"), dict(destination="Goa (DEL)"),
        dict(destination="BOM"), dict(destination="Bombay"), dict(origin="London (LGW)", destination="LHR"),
        dict(budget=None), dict(budget=0), dict(budget=-1), dict(currency="USD"),
        dict(start_date="2000-01-01"), dict(start_date="2090-02-29"), dict(start_date="20900301"),
        dict(end_date="2090-02-03"), dict(trip_type="roundtrip"),
        dict(trip_type="roundtrip", start_date="2090-03-01", end_date="2090-03-01", days=1),
        dict(trip_type="roundtrip", start_date="2090-03-01", end_date="2090-03-05", days=3),
        dict(travelers=2), dict(travelers=3, infants=2), dict(adults=True),
        dict(cabin_class="J"), dict(max_stops="unlimited"),
    ]:
        yield trip_form(**changes)


def test_strict_form_and_inclusive_duration():
    for item in invalid_forms():
        with pytest.raises(ValidationError):
            TripFormRequest.model_validate(item)
    form = trip_form(trip_type="roundtrip", start_date="2090-04-01", end_date="2090-04-05")
    del form["days"]
    assert TripFormRequest.model_validate(form).days == 5
    form.update(trip_type="oneway", end_date=None)
    assert TripFormRequest.model_validate(form).days == 1


@pytest.mark.parametrize("missing", [True, False])
def test_invalid_http_rejected_before_planning(monkeypatch, isolated_database, missing):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: False)
    with TestClient(main.app) as client:
        service = client.app.state.service
        token = client.post("/api/v1/session").json()["token"]
        submit, reserve = Mock(), Mock()
        monkeypatch.setattr(service, "submit", submit)
        monkeypatch.setattr(provider_limits.limits, "reserve", reserve)
        for body in invalid_forms():
            if (len(body) < len(trip_form())) != missing:
                continue
            response = client.post("/api/v1/trips", json=body, headers={"Authorization": "Bearer "+token})
            assert response.status_code == 422 and response.json()["code"] == "invalid_input"
        submit.assert_not_called()
        reserve.assert_not_called()


def proposal(tool="search_flights", **args):
    return AIMessage(content=json.dumps({"tasks": [
        dict(description="Search", tool_name=tool, arguments=args)]}))


@pytest.mark.parametrize("notes", ["Flights only", None])
def test_authenticated_form_graph_and_readback(notes, isolated_database, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: False)
    with TestClient(main.app) as client:
        graph = client.app.state.service.coordinator
        token = client.post("/api/v1/session").json()["token"]
        headers = {"Authorization": "Bearer "+token}
        model = Mock()
        model.invoke.side_effect = [
            AIMessage(content="invalid"),
            proposal(departure_iata="DEL", arrival_iata="LHR", flight_date="2001-01-01",
                     adults=9, children=0, infants=0, currency="EUR", cabin_class="FIRST", max_stops="ANY"),
        ]
        graph.llm_client = llm.Models("groq", [("offline", model)])
        graph.executor_router.execute = Mock(return_value=ToolResult(success=True, data=[]))
        end = (date.today()+timedelta(days=62)).isoformat()
        body = trip_form("Goa (GOX)", custom_notes=notes, trip_type="roundtrip", end_date=end,
                         max_stops="ONE_STOP", cabin_class="BUSINESS", travelers=4,
                         adults=2, children=1, infants=1, budget=34000)
        response = client.post("/api/v1/trips", json=body, headers=headers)
        assert response.status_code == 200
        assert model.invoke.call_count == 2
        assert all(not isinstance(c.args[0], str) for c in model.invoke.call_args_list)
        tasks = {c.args[0].tool_name:c.args[0].arguments for c in graph.executor_router.execute.call_args_list}
        assert set(tasks) == ({"search_flights"} if notes else {"search_flights","search_hotels","search_places"})
        assert tasks["search_flights"] == dict(departure_iata="BOM", arrival_iata="GOX",
            flight_date=body["start_date"], return_date=end, adults=2, children=1, infants=1,
            cabin_class="BUSINESS", trip_class="J", currency="INR", max_stops="ONE_STOP")
        saved = client.get("/api/v1/trips/"+response.json()["trip_id"], headers=headers).json()
        assert saved == response.json()
        assert saved["budget"] == 34000 and saved["travelers"] == 4 and saved["days"] == 3
        assert saved["structured_data"]["flights"] == []


def test_legacy_snapshot_readable_without_new_form_fields(isolated_database, monkeypatch):
    from app import main
    from app.database import store

    save = store.save_trip

    def save_legacy(conn, owner, cid, response, request, now, facts):
        # Historical submissions could omit dates and use a free-text destination.
        legacy = {"destination": "Kochi, Munnar", "budget": None}
        save(conn, owner, cid, {**response, **legacy}, request, now, legacy)

    monkeypatch.setattr(store, "save_trip", save_legacy)
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: False)
    with TestClient(main.app) as client:
        graph = client.app.state.service.coordinator
        graph.llm_client = Mock()
        graph.llm_client.invoke.return_value = proposal()
        graph.executor_router.execute = Mock(return_value=ToolResult(success=True, data=[]))
        headers = {"Authorization": "Bearer " + client.post("/api/v1/session").json()["token"]}
        path = "/api/v1/trips"
        created = client.post(path, json=trip_form(custom_notes="Flights only"), headers=headers)
        assert created.status_code == 200
        detail = path + "/" + created.json()["trip_id"]
        for saved in (client.get(path, headers=headers).json()[0], client.get(detail, headers=headers).json()):
            assert saved["destination"] == "Kochi, Munnar" and saved["budget"] is None
        other = {"Authorization": "Bearer " + client.post("/api/v1/session").json()["token"]}
        assert client.get(detail, headers=other).status_code == 404


def test_independent_invalid_tasks_cannot_evade_termination_by_reordering():
    from app.agents.planner_subgraph import Recoverability, ValidationResult, reject_plan
    config = {"configurable": {"validation_history": {"seen": set()}}}
    tasks = [{"tool_name": name} for name in ("search_places", "search_hotels")]
    for proposal_tasks in (tasks, tasks[::-1]):
        validation = ValidationResult(valid=False)
        reject_plan(config, validation, "scope_mismatch", proposal_tasks, ValueError())
    assert validation.recoverable == Recoverability.FATAL
    dependent = {"tool_name": "search_flights", "depends_on": [1]}
    for ordered in (tasks, tasks[::-1]):
        validation = ValidationResult(valid=False)
        reject_plan(config, validation, "scope_mismatch", [*ordered, dependent], ValueError())
        assert validation.recoverable == Recoverability.RECOVERABLE


def test_terminal_date_failure_and_equivalent_proposals(caplog):
    from app.agents.coordinator_agent import CoordinatorAgent
    from app.api.v1.endpoints.trips import CreateTripRequest
    from app.agents.graph_nodes import infer
    agent = CoordinatorAgent()
    agent.executor_router.execute = Mock()
    model = Mock()
    agent.llm_client = model
    identity = ops.request.set(str(uuid4()))
    try:
        model.invoke.return_value = AIMessage(content='{"preferences":{"flight_class":"PRIVATE"}}')
        assert infer("PRIVATE", model)[-1] == "failed"
        assert "reason=invalid_cabin" in caplog.text
        for dated in [False, True]:
            form = (TripFormRequest(**trip_form(custom_notes="Flights only")) if dated else
                    CreateTripRequest(destination="Jaipur", custom_notes="Flights only"))
            memory = ConversationMemory()
            memory.source = "explicit"
            memory.requirements = form.model_dump(mode="json", exclude={"custom_notes"})
            model.reset_mock()
            model.invoke.side_effect = ([proposal("search_places", city="PRIVATE"),
                AIMessage(content='{"tasks":[{"arguments":{"city":"PRIVATE"},"description":"Changed","tool_name":"search_places"}]}')]
                if dated else [proposal()])
            result = agent.run_full(trip_goal(form), memory=memory)
            assert not result["validation_result"].valid
            assert model.invoke.call_count == (2 if dated else 1)
        assert "reason=missing_flight_date" in caplog.text and "reason=repeated_invalid_plan" in caplog.text
        assert "PRIVATE" not in caplog.text
        agent.executor_router.execute.assert_not_called()
    finally:
        ops.request.reset(identity)


def test_notes_only_and_replanner_rate_limit(monkeypatch, caplog):
    from app.agents.coordinator_agent import CoordinatorAgent
    from groq import RateLimitError
    import httpx
    agent = CoordinatorAgent()
    agent.executor_router.execute = Mock()
    model, fallback = Mock(), Mock()
    agent.llm_client = llm.Models("groq", [("offline", model), ("secondary", fallback)])
    form = TripFormRequest(**trip_form(custom_notes="Flights only, prefer morning"))
    memory = ConversationMemory()
    memory.source = "explicit"
    memory.requirements = form.model_dump(mode="json", exclude={"custom_notes"})
    model.invoke.side_effect = [
        AIMessage(content='{"preferences":{"flight_class":"FIRST"},"constraints":{"currency":"EUR"}}'),
        AIMessage(content="invalid"),
        RateLimitError("PRIVATE", body=None, response=httpx.Response(
            429, request=httpx.Request("POST", "https://example.invalid"))),
    ]
    identity = ops.request.set(str(uuid4()))
    active = ops.quota_event.set(ops.Event())
    usage = provider_limits.usage.set({"calls":0})
    try:
        with pytest.raises(ops.QuotaExceeded):
            agent.run_full(trip_goal(form), memory=memory)
        assert model.invoke.call_count == 3
        fallback.invoke.assert_not_called()
        agent.executor_router.execute.assert_not_called()
        prompt = model.invoke.call_args_list[0].args[0]
        assert "prefer morning" in prompt and "Mumbai" not in prompt and "90000" not in prompt
        context = json.loads(model.invoke.call_args_list[1].args[0][-1].content)
        assert context["inferred"]["preferences"]["flight_class"] == "ECONOMY"
        assert context["inferred"]["constraints"]["currency"] == "INR"
        assert "stage=replanner exception=RateLimitError" in caplog.text
        assert "provider=groq reason=upstream_429" in caplog.text and "PRIVATE" not in caplog.text
        assert ops.quota_event.get().is_set() and provider_limits.usage.get()["calls"] == 3
    finally:
        ops.request.reset(identity)
        ops.quota_event.reset(active)
        provider_limits.usage.reset(usage)
