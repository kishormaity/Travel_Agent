"""Offline operational boundaries. Provider implementations never run."""
import asyncio
import time
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock

from trip_form_fixture import trip_form
import pytest
from fastapi.testclient import TestClient
from app.core import operations as ops
from app.agents.flight.agent import FlightAgent
from app.mcp.remote.manager import RemoteMCPClientManager as Manager
from app.core.llm import Models, call
from app.services.geocoding_service import GeocodingService

REAL_INIT, REAL_EXECUTE = Manager.initialize, Manager.execute_tool


@pytest.fixture
def budget():
    token = ops.deadline.set(time.monotonic()+2)
    yield
    ops.deadline.reset(token)


def test_parallel_and_partial(monkeypatch,budget):
    both=Barrier(2,timeout=1)
    agent=FlightAgent()
    seen=[]
    def leg(**kw):
        seen.append((kw,ops.deadline.get()))
        both.wait()
        if kw["departure_iata"]=="BLR":
            raise TimeoutError()
        return SimpleNamespace(success=True,summary="",flights=[dict(price=40,currency="USD",fare_scope="group")],data={})
    monkeypatch.setattr(agent,"execute",leg)
    result=agent.execute_separate_roundtrip_legs("DEL","BLR","2027-01-01","2027-01-07",adults=3,currency="USD")
    assert result["status"]=="PARTIAL" and len(result["leg_errors"])==1
    assert result["outbound_flights"][0]["fare_scope"]=="group"
    assert len(seen)==2 and all(d==ops.deadline.get() and k["adults"]==3 and k["currency"]=="USD" for k,d in seen)


def test_expired_work(budget):
    from app.agents.coordinator_agent import prepare_replan
    from app.agents.execution_subgraph import retry_backoff_node
    ops.deadline.set(time.monotonic()+.02)
    start=time.monotonic()
    with pytest.raises(TimeoutError):
        retry_backoff_node(dict(task=SimpleNamespace(id=1),next_delay=3),{})
    assert time.monotonic()-start<1
    # Timer granularity can leave a fraction of the budget after the rejected backoff.
    # Independently exercise a deadline already in the past at both call sites.
    ops.deadline.set(time.monotonic()-1)
    with pytest.raises(TimeoutError):
        prepare_replan({})
    client=Mock()
    with pytest.raises(TimeoutError):
        call(client,"planner","test")
    client.invoke.assert_not_called()


def test_fallback_exhaustion(budget):
    def run(prompt,**kw):
        assert 0<kw["timeout"]<=2
        ops.deadline.set(time.monotonic()-1)
        raise ConnectionError()
    other=Mock()
    with pytest.raises(TimeoutError):
        call(Models("groq",[("a",Mock(invoke=run)),("b",other)]),"planner","test")
    other.invoke.assert_not_called()


def test_ttl_capacity(monkeypatch):
    geo=GeocodingService()
    monkeypatch.setattr(geo,"_cache",{})
    geo.capacity=1
    first=geo.get_coordinates("Kochi, India")
    first["city"]="tampered"
    hits=ops.counts["geo_hit"]
    assert geo.get_coordinates("Kochi, India")["city"]=="Kochi"
    assert ops.counts["geo_hit"]==hits+1
    geo.ttl=0
    geo.get_coordinates("Jaipur")
    assert len(geo._cache)==1
    misses=ops.counts["geo_miss"]
    geo.get_coordinates("Jaipur")
    assert ops.counts["geo_miss"]==misses+1


@pytest.mark.asyncio
async def test_transport_recovery_and_cleanup(budget):
    mgr=object.__new__(Manager)
    mgr._init_state()
    stopped=Event()
    async def invoke(args):
        try:
            await asyncio.sleep(5)
        finally:
            stopped.set()
    tool=SimpleNamespace(name="fli_search_flights",args_schema={"type":"object"},ainvoke=invoke)
    calls=[]
    async def get(server_name):
        calls.append(server_name)
        if len(calls)==1:
            raise ValueError("PRIVATE")
        return [tool]
    mgr._build_client=lambda: SimpleNamespace(connections={"fli":{}},get_tools=get)
    try:
        await asyncio.gather(REAL_INIT(mgr),REAL_INIT(mgr))
        assert calls==["fli"] and "PRIVATE" not in str(mgr.check_health())
        mgr._refresh=time.monotonic()-1
        await REAL_INIT(mgr)
        thread=mgr._thread
        ops.deadline.set(time.monotonic()+.2)
        result=await asyncio.to_thread(REAL_EXECUTE,mgr,"flight_agent",tool.name,{})
        assert not result["success"] and "timed out" in result["error"]
        assert stopped.wait(1)
    finally:
        await mgr.close()
    assert not thread.is_alive() and not mgr._tools_cache


def test_health_timeout_and_reservation(isolated_database,monkeypatch):
    from app import main
    from app.database import engine
    monkeypatch.setattr(main,"_ensure_fli_running",lambda:False)
    release=Event()
    entered=Event()
    with TestClient(main.app,raise_server_exceptions=False) as client:
        assert client.get("/ready").json()=={"status":"ready","degraded":True}
        with monkeypatch.context() as patch:
            patch.setattr(engine,"verify",Mock(side_effect=engine.Unavailable("PRIVATE")))
            res=client.get("/ready")
            assert res.status_code==503 and "PRIVATE" not in res.text and client.get("/health").status_code==200
        service=main.app.state.service
        headers={"Authorization":"Bearer "+client.post("/api/v1/session").json()["token"]}
        service.seconds=1
        service.capacity=1
        def run(**kw):
            assert ops.request.get()==kw["request_id"] and ops.remaining()<=1
            entered.set()
            release.wait(5)
            return dict(final_response="late")
        monkeypatch.setattr(service.coordinator,"run_full",run)
        def post():
            return client.post("/api/v1/trips",headers=headers,json=trip_form("Paris"))
        try:
            response=post()
            assert entered.is_set() and response.status_code==504
            assert service.active==1 and post().status_code==503
        finally:
            release.set()
        for _ in range(100):
            if not service.active:
                break
            time.sleep(.02)
        assert not service.active and client.get("/api/v1/trips",headers=headers).json()==[]
    assert service.closed


def test_child_early_exit(monkeypatch):
    from app import main
    monkeypatch.setattr(main,"_fli_proc",None)
    monkeypatch.setattr(main.requests,"get",Mock(side_effect=OSError()))
    proc=Mock()
    proc.poll.return_value=1
    monkeypatch.setattr(main.subprocess,"Popen",Mock(return_value=proc))
    assert main._ensure_fli_running() is False and main._fli_proc is None
    proc.poll.assert_called_once()


def test_production_tls(monkeypatch):
    from app.database.engine import engine_for
    monkeypatch.setenv("WAYFARER_ENV","production")
    monkeypatch.setenv("WAYFARER_DATABASE_URL","postgresql://test:test@localhost/test")
    with pytest.raises(ValueError):
        engine_for()


def test_worker_budget_reaches_parallel_graph(monkeypatch,budget):
    from app.agents.coordinator_agent import CoordinatorAgent
    from app.schemas.tool_result import ToolResult
    from langchain_core.messages import AIMessage
    import json
    graph=CoordinatorAgent()
    seen=[]
    gate=Barrier(2,timeout=3)
    def task(t,**kw):
        seen.append((ops.deadline.get(),ops.request.get()))
        gate.wait()
        return ToolResult(success=True,data=[])
    plan=dict(tasks=[dict(description="Find sights",tool_name="search_places",arguments=dict(city=c))
                     for c in ("Paris","Kochi, Japan")])
    graph.executor_router.execute=task
    graph.llm_client=Mock(invoke=lambda prompt: AIMessage(content="{}" if isinstance(prompt,str) else json.dumps(plan)))
    graph.responder.client=Mock()
    ident=ops.request.set("parallel")
    try:
        graph.run_full("Find sights")
    finally:
        ops.request.reset(ident)
    assert seen==[(ops.deadline.get(),"parallel")]*2


def test_followup_country():
    from app.api.v1.endpoints.trips import CreateTripRequest
    from app.services.requirements import revise
    saved=CreateTripRequest(destination="Delhi").model_dump(mode="json")
    assert revise(saved,"Change destination to Kochi, Japan")[0]["destination"]=="Kochi, Japan"
