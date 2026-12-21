import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event, get_ident
from types import SimpleNamespace

from trip_form_fixture import trip_form
import pytest
from fastapi.testclient import TestClient

from app.agents import CoordinatorAgent
from app.schemas.planner.task import TaskStatus


@pytest.fixture
def connected(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        auth = client.post("/api/v1/session")
        assert auth.status_code == 200
        client.headers["Authorization"] = "Bearer " + auth.json()["token"]
        yield client


def fake_progress(index):
    return SimpleNamespace(task_id=index, status=TaskStatus.RUNNING, worker_id=index,
                           description="PRIVATE_DETAILS", error="PRIVATE_ERROR",
                           retry_count=0, execution_time=None, tool_name="search_places")


def test_stream_threads(connected, monkeypatch):
    worker = []
    violations = []
    original = asyncio.Queue.put_nowait
    def check(queue, item):
        if isinstance(item, dict) and item.get("type") == "progress" and get_ident() in worker:
            violations.append(item["task_id"])
        return original(queue, item)
    monkeypatch.setattr(asyncio.Queue, "put_nowait", check)
    def run(self, user_goal, on_progress, **kwargs):
        worker.append(get_ident())
        for i in range(3):
            on_progress(fake_progress(i))
        return {"final_response": "finished"}
    monkeypatch.setattr(CoordinatorAgent, "run_full", run)
    res = connected.post("/api/v1/chat/stream", json={"message": "demo"})
    assert worker and not violations
    assert "PRIVATE" not in res.text
    assert res.text.endswith("data: [DONE]\n\n")
    events = [json.loads(x[6:]) for x in res.text.splitlines() if x.startswith("data: {")]
    print("SSE sequence", [e["type"] for e in events], "[DONE]")
    assert [e["type"] for e in events] == ["start", "progress", "progress", "progress", "final_response"]
    assert [e["task_id"] for e in events[1:-1]] == [0, 1, 2]
    assert {e["request_id"] for e in events} == {res.headers["x-request-id"]}
    assert len({e["conversation_id"] for e in events}) == 1


def test_overlap(connected, monkeypatch):
    entered, release = Event(), Event()
    def run(self, user_goal, **kwargs):
        if user_goal == "block":
            entered.set()
            assert release.wait(10)
        return {"final_response": "finished"}
    monkeypatch.setattr(CoordinatorAgent, "run_full", run)
    chat = "/api/v1/chat"
    cid = connected.post(chat, json={"message": "first"}).json()["conversation_id"]
    with ThreadPoolExecutor() as pool:
        first = pool.submit(connected.post, chat, json={"message": "block", "conversation_id": cid})
        try:
            assert entered.wait(5)
            result = connected.post(chat, json={"message": "again", "conversation_id": cid})
            assert result.status_code == 409
            assert connected.post(chat, json={"message": "other"}).status_code == 200
        finally:
            release.set()
        assert first.result().status_code == 200
    assert connected.post(chat, json={"message": "again", "conversation_id": cid}).status_code == 200


def test_terminal_and_failure_recovery(connected, monkeypatch):
    def run(self, user_goal, on_progress, **kwargs):
        for i in range(100):
            on_progress(fake_progress(i))
        if user_goal == "fail":
            raise RuntimeError("PRIVATE")
        return {"final_response": "finished"}
    monkeypatch.setattr(CoordinatorAgent, "run_full", run)
    payload = {"message": "fail"}
    for message, terminal in [("fail", "error"), ("ok", "final_response")]:
        payload["message"] = message
        res = connected.post("/api/v1/chat/stream", json=payload)
        assert res.status_code == 200 and "PRIVATE" not in res.text
        events = [json.loads(x[6:]) for x in res.text.splitlines() if x.startswith("data: {")]
        payload["conversation_id"] = events[0]["conversation_id"]
        assert [e["type"] for e in events if e["type"] != "progress"] == ["start", terminal]
        assert res.text.count("[DONE]") == 1
        print("stream", terminal, len(events)-2, "progress, DONE")


@pytest.mark.asyncio
async def test_bounded_backlog():
    from app.api.v1.endpoints.chat import ProgressBridge
    from concurrent.futures import Future
    bridge = ProgressBridge(2)
    job = Future()
    job.set_result({"response": "ok", "structured_data": {}})
    for i in range(100):
        bridge.progress(fake_progress(i))
    bridge.complete(job)
    messages = [e async for e in bridge.events("cid", "rid")]
    assert len(messages) == 5
    assert [json.loads(e[6:])["task_id"] for e in messages[1:3]] == [0, 1]
    assert "final_response" in messages[3] and "[DONE]" in messages[4]
    assert bridge.closed.is_set()


@pytest.mark.asyncio
async def test_disconnect_keeps_reservation(connected, monkeypatch):
    service = connected.app.state.service
    service.capacity = 2
    service.max_conversations = 2
    entered, release = Event(), Event()
    jobs = []
    submit = service.submit
    def observe(*args):
        cid, job = submit(*args)
        jobs.append(job)
        return cid, job
    monkeypatch.setattr(service, "submit", observe)
    def run(self, user_goal, on_progress, **kwargs):
        if user_goal == "block":
            entered.set()
            assert release.wait(10)
            on_progress(fake_progress(1))
        return {"final_response": user_goal}
    monkeypatch.setattr(CoordinatorAgent, "run_full", run)
    stream = "/api/v1/chat/stream"
    incoming = asyncio.Queue()
    incoming.put_nowait({"type": "http.request", "body": b'{"message":"block"}'})
    events = []
    async def send(event):
        if event.get("body"):
            events.append(event["body"])
            incoming.put_nowait({"type": "http.disconnect"})
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "method": "POST", "path": stream, "query_string": b"", "scheme": "http",
             "headers": [(b"content-type", b"application/json"),
                         (b"authorization", connected.headers["authorization"].encode())]}
    try:
        await asyncio.wait_for(connected.app(scope, incoming.get, send), 5)
        assert entered.wait(5) and len(events) == 1
        cid = json.loads(events[0][6:])["conversation_id"]
        payload = {"message": "again", "conversation_id": cid}
        assert connected.post(stream, json=payload).status_code == 409
        assert connected.post("/api/v1/chat", json=payload).status_code == 409
        service.capacity = 1
        assert connected.post("/api/v1/trips", json=trip_form("Goa")).status_code == 503
        service.capacity = 2
        assert len(jobs) == 1 and service.active == 1
        for i in range(3):
            res = connected.post(stream, json={"message": "independent"})
            assert res.status_code == 200 and cid not in res.text
        assert connected.post(stream, json=payload).status_code == 409
    finally:
        release.set()
    await asyncio.wrap_future(jobs[0])
    assert len(events) == 1 and service.active == 0
    assert connected.post(stream, json=payload).status_code == 200
    print("disconnect -> 409 while running -> 200 after exit")


def test_concurrent_owned_streams_use_real_graph(connected):
    from threading import Barrier
    from unittest.mock import Mock
    from langchain_core.messages import AIMessage

    service = connected.app.state.service
    coord = service.coordinator
    gate = Barrier(2, timeout=10)
    prompts = []
    def reply(prompt):
        if isinstance(prompt, str):
            return AIMessage(content="{}")
        prompts.append(str(prompt))
        gate.wait()
        return AIMessage(content='{"tasks":[]}')
    coord.llm_client = Mock()
    coord.llm_client.invoke.side_effect = reply
    coord.responder.generate_response = lambda goal, plan: goal
    headers = [dict(Authorization="Bearer " + connected.post("/api/v1/session").json()["token"])
               for _ in range(2)]
    markers = ["OWNER_ALPHA", "OWNER_BETA"]
    with ThreadPoolExecutor() as pool:
        futures = [pool.submit(connected.post, "/api/v1/chat/stream", headers=header, json={"message": marker})
                   for header, marker in zip(headers, markers)]
        responses = [f.result() for f in futures]
    assert len(prompts) == 2
    for prompt in prompts:
        assert sum(m in prompt for m in markers) == 1
    assert len({r.headers["x-request-id"] for r in responses}) == 2
    for i, res in enumerate(responses):
        assert markers[i] in res.text and markers[1-i] not in res.text
        events = [json.loads(line[6:]) for line in res.text.splitlines() if line.startswith("data: {")]
        assert [e["type"] for e in events] == ["start", "final_response"]
    assert not coord._running and service.active == 0
    saver = coord.checkpoint_provider.get_checkpointer()
    assert not saver.storage and not saver.writes and not saver.blobs
