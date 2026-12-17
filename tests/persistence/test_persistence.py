"""Real isolated PostgreSQL tests. No coordinator or store object survives restart."""
import secrets
from contextlib import contextmanager
from types import SimpleNamespace
from threading import Event
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import main
from app.services.orchestration import Orchestrator

TRIPS = "/api/v1/trips"
CHAT = "/api/v1/chat"
SESSION = "/api/v1/session"


class Agent:
    def __init__(self):
        self.calls = []

    def run_full(self, user_goal, memory, **kwargs):
        self.calls.append(([m.content for m in memory.messages], memory.summary, memory.summarized_up_to))
        memory.add_user_message(user_goal)
        if user_goal == "fail":
            raise ValueError("private")
        memory.summary = "Jaipur context"
        memory.summarized_up_to = len(memory.messages)
        memory.add_assistant_message("reply")
        rows = [dict(airline="Demo", currency="INR", price=None, price_source="unavailable",
                     fare_scope="unknown", raw_payload="PRIVATE")]
        task = SimpleNamespace(tool_name="search_flights", status="completed", error=None,
                               result=rows, arguments={}, execution_time=0)
        return dict(final_response="Jaipur itinerary " + str(len(memory.messages)),
                    execution_plan=SimpleNamespace(tasks={1: task}))


@pytest.fixture(autouse=True)
def config(monkeypatch, offline_attempts):
    monkeypatch.setenv("WAYFARER_SESSION_SECRET", secrets.token_hex(32))
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)


@contextmanager
def restart(monkeypatch, now=None):
    agent = Agent()
    monkeypatch.setattr(main.app.state, "service_factory", lambda: Orchestrator(agent))
    with TestClient(main.app, raise_server_exceptions=False) as client:
        service = main.app.state.service
        if now is not None:
            service.clock = lambda: now
        yield client, service, agent
    assert service.closed and not service.sessions


def auth(c):
    return {"Authorization": "Bearer " + c.post(SESSION).json()["token"]}


def plan(c, a, name="Jaipur"):
    result = c.post(TRIPS, headers=a, json={"destination": name, "days": 3})
    assert result.status_code == 200
    return result.json()


def follow(c, a, trip, message="Plan a 3-day Jaipur trip"):
    return c.post(CHAT, headers=a, json=dict(message=message, save_revision=True, conversation_id=trip["conversation_id"]))


def test_real_restart_and_isolation(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a, b = auth(c), auth(c)
        first, second = plan(c, a), plan(c, a, "Delhi")
        other = plan(c, b, "Goa")
        path = TRIPS + "/" + first["trip_id"]
        assert "PRIVATE" not in str(first)
    with restart(monkeypatch) as (c, new, agent):
        assert service is not new and service.engine is not new.engine
        assert c.get(path, headers=a).json() == first
        assert c.get(path, headers=b).status_code == follow(c, b, first).status_code == 404
        assert {t["trip_id"] for t in c.get(TRIPS, headers=a).json()} == {first["trip_id"],second["trip_id"]}
        assert len(c.get(TRIPS + "?limit=1", headers=a).json()) == 1
        assert follow(c, a, first).status_code == 200
        messages, summary, boundary = agent.calls[-1]
        assert len(messages) == 2 and "Jaipur" in messages[0] and "Delhi" not in messages[0].splitlines()[1]
        assert (summary, boundary) == ("Jaipur context", 1)
        assert follow(c, a, second).status_code == 200
        assert "Delhi" in agent.calls[-1][0][0]
        assert follow(c, b, other).status_code == 200
        assert "Goa" in agent.calls[-1][0][0]
    with restart(monkeypatch) as (c, new, agent):
        revision = c.get(path, headers=a).json()
        data = revision["structured_data"]
        assert data["trip_id"] == first["trip_id"] == revision["trip_id"]
        assert revision["itinerary_markdown"].endswith("4")
        assert data["budget"]["estimated_total"] is data["budget"]["is_within_budget"] is None
        assert data["flights"][0]["price_source"] == "unavailable"
        assert data["flights"][0]["price"] is None
        assert c.delete(path,headers=b).status_code == 404
        assert c.delete(path,headers=a).status_code == 200
        assert follow(c,a,first).status_code == 404
        assert c.get(path,headers=a).status_code == 404
        print("Fresh lifespans: two owners, ordered memory, summary, revision, partial quote and deletion passed")


def count(service, table):
    with service.engine.connect() as conn:
        return conn.scalar(text(f"SELECT count(*) FROM {table}"))


def test_migration_lifecycle(monkeypatch):
    from alembic.config import Config
    from alembic import command
    from app.database.engine import Unavailable
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    with restart(monkeypatch) as (_, service, _):
        assert count(service, "sessions") == 0
        with service.engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "f001"
            print("PostgreSQL migration f001", conn.scalar(text("SHOW server_version")))
    command.downgrade(config, "base")
    with pytest.raises(Unavailable):
        Orchestrator(Agent())
    command.upgrade(config, "head")


def test_expiry_revocation_tampering_and_cleanup(monkeypatch):
    now = 1700000000
    with restart(monkeypatch, now) as (c, service, _):
        first, second = auth(c), auth(c)
        plan(c, first)
        plan(c, second)
        assert c.delete(SESSION, headers=first).status_code == 200
        assert count(service,"sessions") == 2
    with restart(monkeypatch, now+1) as (c, service, _):
        assert c.get(TRIPS, headers=first).status_code == 401
        altered = second["Authorization"][:-1] + ("0" if second["Authorization"][-1] != "0" else "1")
        assert c.get(TRIPS, headers={"Authorization":altered}).status_code == 401
        assert c.get(TRIPS, headers=second).status_code == 200
        service.sweep()
        assert count(service,"sessions") == 1
    with restart(monkeypatch, now+service.ttl) as (c, service, _):
        assert c.get(TRIPS, headers=second).status_code == 401
        service.sweep()
        for table in ["sessions","conversations","messages","trips","trip_revisions"]:
            assert count(service,table) == 0


def test_transaction_failure_after_memory_write(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        t = plan(c,a)
        with service.engine.begin() as conn:
            conn.execute(text("ALTER TABLE trip_revisions ADD CONSTRAINT private_failure CHECK (revision < 2)"))
        failed = follow(c,a,t)
        assert failed.status_code == 503 and "private_failure" not in failed.text
        assert service.active == 0 and len(agent.calls) == 2
        assert count(service,"messages") == 2
        assert count(service,"trip_revisions") == 1
        assert c.get(TRIPS+"/"+t["trip_id"],headers=a).json() == t
        assert follow(c,a,t,"fail").status_code == 500
        assert count(service,"messages") == 2
        with service.engine.begin() as conn:
            conn.execute(text("ALTER TABLE trip_revisions DROP CONSTRAINT private_failure"))
        assert follow(c,a,t).status_code == 200
        assert len(agent.calls[-1][0]) == 2
        assert count(service,"messages") == 4


def test_storage_outage(monkeypatch):
    from app.database.engine import Unavailable
    with restart(monkeypatch) as (c, service, _):
        a = auth(c)
        with service.engine.begin() as conn:
            conn.execute(text("ALTER TABLE sessions RENAME TO private_unavailable"))
        for response in (c.get(TRIPS, headers=a),c.post(SESSION)):
            assert response.status_code == 503
            assert "private" not in response.text and "postgresql" not in response.text
        assert service.active == 0
    monkeypatch.setenv("WAYFARER_DATABASE_URL","postgresql+psycopg://127.0.0.1:1/missing")
    with pytest.raises(Unavailable, match="Storage unavailable"):
        Orchestrator(Agent())


def test_active_deletion_and_concurrency(monkeypatch):
    with restart(monkeypatch) as (c, service, agent), ThreadPoolExecutor(1) as pool:
        a = auth(c)
        first, second = plan(c,a), plan(c,a)
        entered, release = Event(), Event()
        original = agent.run_full

        def blocking(**kw):
            if kw["user_goal"] == "wait":
                entered.set()
                assert release.wait(15)
            return original(**kw)

        agent.run_full = blocking
        job = pool.submit(follow,c,a,first,"wait")
        try:
            assert entered.wait(5)
            assert service.engine.pool.checkedout() == 0
            assert follow(c,a,first).status_code == 409
            assert c.delete(TRIPS+"/"+first["trip_id"],headers=a).status_code == 409
            assert follow(c,a,second).status_code == 200
            assert c.delete(SESSION,headers=a).status_code == 200
            service.sweep()
            assert count(service,"trips") == 2
        finally:
            release.set()
        assert job.result().status_code == 401
        assert service.active == 0
        service.sweep()
        assert count(service,"trips") == 0


def test_bounded_history_and_deduplication(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        t = plan(c,a)
        for i in range(13):
            assert follow(c,a,t,"Jaipur "+str(i)).status_code == 200
        assert count(service,"trip_revisions") == 5
        assert count(service,"messages") == 24
        with service.engine.connect() as conn:
            assert conn.scalar(text("SELECT count(DISTINCT id) FROM messages")) == 24
            assert conn.scalar(text("SELECT boundary FROM conversations")) == 23
            assert conn.scalar(text("SELECT max(revision) FROM trip_revisions")) == 14
    with restart(monkeypatch) as (c, service, agent):
        assert follow(c,a,t).status_code == 200
        messages, _, boundary = agent.calls[-1]
        assert len(messages) == 24 and boundary == 23
        assert messages[::2] == ["Jaipur "+str(i) for i in range(1,13)]


def test_oversize_rejected(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        agent.run_full = lambda **kw: {"final_response":"x"*500001}
        assert c.post(TRIPS,headers=a,json={"destination":"Jaipur"}).status_code == 502
        assert count(service,"trips") == count(service,"messages") == 0
        assert service.active == 0


def test_suggestions_and_unsuccessful_updates_do_not_replace_plan(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        original = plan(c,a)
        suggestion = c.post(CHAT, headers=a, json={"conversation_id":original["conversation_id"],
                                                   "message":"Can we add a day?"})
        assert suggestion.status_code == 200 and suggestion.json()["revision_saved"] is False
        agent.run_full = lambda **kw: {"final_response":"No results"}
        assert follow(c,a,original).json()["revision_saved"] is False
        assert count(service,"trip_revisions") == 1
        assert c.get(TRIPS+"/"+original["trip_id"], headers=a).json() == original


def test_repeat_commit_and_secret_filter(monkeypatch):
    from app.database import store
    from app.database.engine import transaction
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        visitor = service.authenticate(a["Authorization"])
        token = a["Authorization"].split()[1]
        trip = plan(c,a)
        assert follow(c,a,trip,token).status_code == 200
        cid = trip["conversation_id"]
        with transaction(service.engine) as conn:
            memory = store.load(conn, visitor.owner,cid)
            request = conn.scalar(text("SELECT last_request FROM conversations"))
            assert token not in str(memory.messages)
            assert token not in str(conn.execute(text("SELECT snapshot FROM trip_revisions")).all())
        assert not store.commit(service.engine, visitor.owner, cid, request, memory,
                                {}, service.clock(), lambda value:value)
        assert count(service,"messages") == 4
        assert count(service,"trip_revisions") == 2


def test_initial_write_failure_and_retry(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a = auth(c)
        with service.engine.begin() as conn:
            conn.execute(text("ALTER TABLE trip_revisions ADD CONSTRAINT force_failure CHECK(false)"))
        result = c.post(TRIPS, headers=a, json={"destination":"Jaipur"})
        assert result.status_code == 503 and len(agent.calls) == 1
        assert count(service,"messages") == count(service,"trips") == 0
        assert service.active == 0
        with service.engine.begin() as conn:
            conn.execute(text("ALTER TABLE trip_revisions DROP CONSTRAINT force_failure"))
        plan(c,a)
        assert count(service,"trips") == 1


def test_revision_metadata_restart(monkeypatch):
    with restart(monkeypatch) as (c, service, agent):
        a=auth(c)
        first=plan(c,a)
        path=TRIPS+"/"+first["trip_id"]
        assert follow(c,a,first,"Change destination to Goa, budget USD 700, 2 adults").json()["revision_saved"]
    with restart(monkeypatch) as (c, service, agent):
        assert follow(c,a,first,"Make it 5 days").json()["revision_saved"]
        current=c.get(path,headers=a).json()
        assert [current[k] for k in ("destination","days","travelers","currency","budget")]==["Goa",5,2,"USD",700]
        with service.engine.connect() as conn:
            snapshot=conn.execute(text("SELECT snapshot FROM trip_revisions ORDER BY revision DESC LIMIT 1")).scalar()
        assert snapshot["original_request"]["destination"]=="Jaipur"
        assert snapshot["validated_request"]["destination"]=="Goa"
        assert not follow(c,a,first,"4 adults and 6 adults").json()["revision_saved"]
