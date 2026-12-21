import json
from trip_form_fixture import trip_form
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/trips", None), ("GET", "/trips/unknown", None),
    ("POST", "/trips", {"destination": "Goa"}), ("POST", "/chat", {"message": "hello"}),
    ("POST", "/chat/stream", {"message": "hello"}),
])
def test_require_session(client, method, path, body, monkeypatch):
    from app.agents import CoordinatorAgent
    calls = []
    def stub(*args, **kwargs):
        calls.append(1)
        return {"final_response": "demo"}
    monkeypatch.setattr(CoordinatorAgent, "run_full", stub)
    res = client.request(method, "/api/v1" + path, json=body)
    assert not calls
    assert res.status_code == 401


def test_get_stream_removed(client, monkeypatch):
    from app.agents import CoordinatorAgent
    monkeypatch.setattr(CoordinatorAgent, "run_full", lambda *a, **kw: {"final_response": "demo"})
    assert client.get("/api/v1/chat/stream?message=demo").status_code == 405


def test_public_boundaries(client):
    assert "providers" not in client.get("/ready").text
    res = client.options("/api/v1/chat", headers={"Origin": "https://untrusted.invalid",
                                                  "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in res.headers


def test_sanitized_errors(client, monkeypatch):
    from app.agents import CoordinatorAgent
    def crash(*a, **kw):
        raise RuntimeError("SYNTHETIC_INTERNAL")
    monkeypatch.setattr(CoordinatorAgent, "run_full", crash)
    session = client.post("/api/v1/session").json()
    res = client.post("/api/v1/chat", json={"message": "demo"},
                      headers={"Authorization": "Bearer " + session.get("token", "")})
    assert "SYNTHETIC_INTERNAL" not in res.text
    assert res.status_code == 500 and res.json()["request_id"]


def test_plan_size_limit(mock_runnable_config):
    from app.agents.planner_subgraph import parse_and_map_node
    from app.schemas.planner.execution_plan import ExecutionPlan
    tasks = [{"tool_name": "llm_reasoning", "description": "demo"}] * 33
    result = parse_and_map_node({"execution_plan": ExecutionPlan(), "llm_response": json.dumps({"tasks": tasks})},
                                mock_runnable_config)
    assert not result["validation_result"].valid


def auth(client):
    return {"Authorization": "Bearer " + client.post("/api/v1/session").json()["token"]}


def test_trip_chat_planner_context(client, capfd):
    from unittest.mock import Mock
    from langchain_core.messages import AIMessage

    service = client.app.state.service
    agent = service.coordinator
    seen = []
    from app.schemas.tool_result import ToolResult
    agent.executor_router.execute = Mock(return_value=ToolResult(success=True, data=[]))
    agent.llm_client = Mock()
    def reply(prompt):
        if isinstance(prompt, str):
            return AIMessage(content="{}")
        seen.append(str(prompt))
        return AIMessage(content='{"tasks":[]}')
    agent.llm_client.invoke.side_effect = reply
    agent.responder.client = Mock()
    agent.responder.client.invoke.return_value = AIMessage(content="SYNTHETIC_REPORT")
    a, b = auth(client), auth(client)
    trip = client.post("/api/v1/trips", headers=a, json=trip_form("Goa",custom_notes="TRIP_ALPHA",days=1)).json()
    for headers, message in [(a, "SECOND_CONTEXT"), (b, "THIRD_CONTEXT")]:
        assert client.post("/api/v1/chat", headers=headers, json={"message": message}).status_code == 200
        assert "TRIP_ALPHA" not in seen[-1]
    query = {"conversation_id": trip["conversation_id"], "message": "FOLLOW_UP"}
    assert client.post("/api/v1/chat", headers=a, json=query).status_code == 200
    assert "TRIP_ALPHA" in seen[-1] and "FOLLOW_UP" in seen[-1]
    assert "SECOND_CONTEXT" not in seen[-1] and "THIRD_CONTEXT" not in seen[-1]
    assert len(seen) == 4
    # A dated general form also schedules the flight component.
    assert sorted(c.args[0].tool_name for c in agent.executor_router.execute.call_args_list) == [
        "search_flights", "search_places"]
    saver = agent.checkpoint_provider.get_checkpointer()
    assert not saver.storage and not saver.writes and not saver.blobs
    logs = "".join(capfd.readouterr())
    assert "TRIP_ALPHA" not in logs and "SYNTHETIC_REPORT" not in logs


def test_validation_rate_and_body(client):
    from unittest.mock import Mock
    service = client.app.state.service
    service.coordinator.run_full = Mock(return_value={"final_response": "ok"})
    clock = [1700000000]
    service.clock = lambda: clock[0]
    service.rate = 2
    headers = auth(client)
    chat = "/api/v1/chat"
    bad = client.post(chat, headers=headers, json={"message": "SENSITIVE"*500})
    assert bad.status_code == 422 and "SENSITIVE" not in bad.text
    assert bad.json()["request_id"] == bad.headers["x-request-id"]
    assert client.post(chat, headers=headers, json={"message": "x"*40000}).status_code == 413
    assert client.post(chat, headers=headers, json={"message": "one"}).status_code == 200
    assert client.post(chat, headers=headers, json={"message": "two"}).status_code == 429
    assert service.coordinator.run_full.call_count == 1
    clock[0] += 60
    assert client.post(chat, headers=headers, json={"message": "next"}).status_code == 200


def test_session_capacity_and_eviction(client):
    from unittest.mock import Mock
    service = client.app.state.service
    service.max_sessions = service.max_conversations = 1
    service.coordinator.run_full = Mock(return_value={"final_response": "ok"})
    headers = auth(client)
    assert client.post("/api/v1/session").status_code == 503
    old = client.post("/api/v1/trips", headers=headers, json=trip_form("Goa")).json()
    assert client.post("/api/v1/chat", headers=headers, json={"message": "new"}).status_code == 503
    assert client.get("/api/v1/trips/"+old["trip_id"], headers=headers).json() == old
    assert client.post("/api/v1/chat", headers=headers, json={
        "message": "old", "conversation_id": old["conversation_id"]}).status_code == 200
    assert client.delete("/api/v1/trips/"+old["trip_id"], headers=headers).status_code==200
    first=client.post("/api/v1/chat",headers=headers,json={"message":"new"}).json()
    assert client.post("/api/v1/chat",headers=headers,json={"message":"next"}).status_code==200
    assert client.post("/api/v1/chat",headers=headers,json={
        "message":"old","conversation_id":first["conversation_id"]}).status_code==404
    assert len(next(iter(service.sessions.values())).conversations) == 1


def test_cors_config(client, monkeypatch):
    from app.api.security import allowed_origins
    preflight = client.options("/api/v1/chat", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-credentials" not in preflight.headers
    monkeypatch.setenv("WAYFARER_ENV", "production")
    assert allowed_origins() == []
    with pytest.raises(ValueError):
        client.app.state.service_factory()
    monkeypatch.setenv("WAYFARER_ORIGINS", "*")
    with pytest.raises(ValueError):
        allowed_origins()


def test_response_drops_provider_secrets(client, monkeypatch):
    from unittest.mock import Mock
    service = client.app.state.service
    service.coordinator.run_full = Mock(return_value={"final_response": "ok"})
    monkeypatch.setattr("app.api.v1.endpoints.chat.extract_structured_trip_data", lambda **kw: {
        "flights": [{"price": 10, "raw_response": "INTERNAL", "api_key": "INTERNAL",
                     "booking_url": "https://demo.invalid/?token=INTERNAL"}]})
    res = client.post("/api/v1/chat", headers=auth(client), json={"message": "demo"})
    assert res.status_code == 200 and "INTERNAL" not in res.text
    assert res.json()["structured_data"]["flights"][0]["price"] == 10


def test_session_issuance_limit(client):
    service = client.app.state.service
    service.issue_rate = 2
    now = [1700000000]
    service.clock = lambda: now[0]
    auth(client)
    auth(client)
    assert client.post("/api/v1/session").status_code == 429
    now[0] += 60
    assert client.post("/api/v1/session").status_code == 200


def test_configured_secret_never_returned(client, monkeypatch):
    from app.core.config import settings
    from unittest.mock import Mock
    marker = "SYNTHETIC_CONFIG_SECRET"
    monkeypatch.setattr(settings, "geoapify_api_key", marker)
    client.app.state.service.coordinator.run_full = Mock(return_value={"final_response": "answer " + marker})
    res = client.post("/api/v1/chat", headers=auth(client), json={"message": "hello"})
    assert res.status_code == 200 and marker not in res.text


def test_managed_flight_does_not_spawn(client, monkeypatch):
    from app.agents.flight import agent
    from unittest.mock import Mock
    probe = Mock(return_value=False)
    monkeypatch.setattr(agent, "_ensure_fli_running", probe)
    monkeypatch.setattr(agent.remote_mcp_manager, "_initialized", True)
    monkeypatch.setattr(agent.remote_mcp_manager, "execute_tool",
                        Mock(return_value={"success": True, "data": {"flights": []}}))
    agent.FlightAgent().execute(departure_iata="CCU", arrival_iata="BLR", flight_date="2027-01-10")
    probe.assert_not_called()


def test_expiry_during_work_and_shutdown(monkeypatch):
    from threading import Event
    from unittest.mock import Mock
    from app import main

    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)
    started, release = Event(), Event()
    def block(**kwargs):
        started.set()
        assert release.wait(10)
        return {"final_response": "done"}

    with TestClient(main.app) as api:
        service = main.app.state.service
        service.coordinator.run_full = Mock(side_effect=block)
        service.max_sessions = 1
        now = [1700000000]
        service.clock = lambda: now[0]
        session = service.authenticate(auth(api)["Authorization"])
        cid, job = service.submit(session, None, "demo", "rid", lambda output, cid: output)
        try:
            assert started.wait(5)
            now[0] += service.ttl
            assert api.post("/api/v1/session").status_code == 503
            assert session.conversations[cid].busy and service.active == 1
        finally:
            release.set()
        job.result(timeout=5)
        assert service.active == 0 and not service.sessions
        assert api.post("/api/v1/session").status_code == 200
    assert service.closed and not service.sessions and not service.issued


def test_memory_retention():
    from app.memory import ConversationMemory
    memory = ConversationMemory()
    for i in range(40):
        memory.add_user_message(str(i))
    memory.summarized_up_to = 30
    memory.summary = "s" * 7000
    memory.trim()
    assert len(memory.messages) == 24 and memory.messages[0].content == "16"
    assert memory.summarized_up_to == 14 and len(memory.summary) == 6000
