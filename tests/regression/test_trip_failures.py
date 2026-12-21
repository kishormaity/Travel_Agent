import httpx
from trip_form_fixture import trip_form
import pytest
from unittest.mock import Mock
from fastapi.testclient import TestClient
from groq import AuthenticationError, BadRequestError, InternalServerError, RateLimitError
from langchain_core.messages import AIMessage

from app.core import llm, provider_limits
from app.schemas.tool_result import ToolResult


@pytest.fixture
def graph(monkeypatch, isolated_database):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: False)
    monkeypatch.setattr(provider_limits.limits, "production", True)
    monkeypatch.setattr(provider_limits.limits, "config", {"groq": {"rpm": 10, "cost": 1, "credits": 10}})
    model = Mock()
    with TestClient(main.app) as client:
        agent = client.app.state.service.coordinator
        agent.llm_client = llm.Models("groq", [(name, model) for name, _ in agent.llm_client.clients])
        agent.responder.client = agent.llm_client
        agent.executor_router.execute = Mock(return_value=ToolResult(success=True, data=[]))
        token = client.post("/api/v1/session").json()["token"]
        def post():
            return client.post("/api/v1/trips", headers={"Authorization": "Bearer " + token},
                               json=trip_form(custom_notes="PRIVATE_GOAL"))
        yield model, post


@pytest.mark.parametrize("error,code,want,count", [
    (AuthenticationError, 401, 503, 1), (BadRequestError, 400, 502, 2),
    (InternalServerError, 503, 502, 6), (RateLimitError, 429, 429, 1),
])
def test_model_http_failure(graph, error, code, want, count, capfd, caplog):
    model, post = graph
    model.invoke.side_effect = error("PRIVATE_EXCEPTION", body=None, response=httpx.Response(
        code, request=httpx.Request("POST", "https://example.invalid")))
    res = post()
    logs = "".join(capfd.readouterr()) + caplog.text
    assert f"request_id={res.headers['X-Request-ID']}" in logs
    assert f"exception={error.__name__} source=app.core.llm:" in logs
    assert "stage=preferences" in logs
    if count > 1:
        assert "stage=planner" in logs
    assert "PRIVATE_EXCEPTION" not in logs + res.text and "PRIVATE_GOAL" not in logs + res.text
    assert res.status_code == want
    assert model.invoke.call_count == count
    assert res.headers["X-Request-ID"] == res.json()["request_id"]


def test_unconfigured_allowance(graph, caplog):
    model, post = graph
    provider_limits.limits.config.clear()
    assert post().status_code == 429
    model.invoke.assert_not_called()
    assert "stage=missing_model_allowance" in caplog.text


def test_bad_preferences_can_recover(graph):
    model, post = graph
    model.invoke.side_effect = [AIMessage(content="invalid"), AIMessage(content='{"tasks":[]}'),
                                AIMessage(content='{"advice":"timing"}')]
    assert post().status_code == 200


def test_unknown_failure_is_diagnosed_without_request_or_error_body(graph, caplog):
    model, post = graph
    model.invoke.side_effect = [AIMessage(content="{}"), RuntimeError("PRIVATE_EXCEPTION")]
    res = post()
    assert res.status_code == 500
    assert res.json()["request_id"] == res.headers["X-Request-ID"]
    assert "stage=graph exception=RuntimeError source=app.core.llm:" in caplog.text
    assert "stage=http_dispatch" in caplog.text
    assert all(value not in res.text + caplog.text for value in ("PRIVATE_EXCEPTION", "PRIVATE_GOAL"))
    assert all(rec.exc_info is None for rec in caplog.records if rec.name == "wayfarer.diagnostics")


def test_model_timeout_has_gateway_status(graph):
    model, post = graph
    model.invoke.side_effect = TimeoutError("PRIVATE_TIMEOUT")
    res = post()
    assert res.status_code == 504 and "PRIVATE_TIMEOUT" not in res.text


def test_unusable_planner_output_is_not_saved_as_a_trip(graph, monkeypatch, caplog):
    from app.database import store
    commit = Mock(wraps=store.commit)
    monkeypatch.setattr(store, "commit", commit)
    model, post = graph
    model.invoke.return_value = AIMessage(content="invalid")
    assert post().status_code == 502
    assert "stage=planner_validation" in caplog.text
    commit.assert_not_called()


def test_groq_transport_rejection_after_malformed_preferences(graph, caplog):
    from langchain_groq import ChatGroq

    model, post = graph
    calls = []

    def dispatch(request):
        calls.append(request.method)
        if len(calls) == 1:
            return httpx.Response(200, json={
                "id": "offline", "object": "chat.completion", "created": 1,
                "model": llm.settings.model_name,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "invalid"}}],
            })
        return httpx.Response(400, json={"error": {"message": "PRIVATE_UPSTREAM_DETAIL"}})

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as transport:
        adapter = ChatGroq(model=llm.settings.model_name, api_key="offline", max_retries=0,
                           http_client=transport)
        model.invoke.side_effect = adapter.invoke
        res = post()
    assert calls == ["POST", "POST"]
    assert res.status_code == 502
    assert "stage=preferences exception=JSONDecodeError" in caplog.text
    assert "stage=planner exception=BadRequestError" in caplog.text
    assert "PRIVATE_UPSTREAM_DETAIL" not in res.text + caplog.text
