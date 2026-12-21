import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import time
from unittest.mock import Mock
from trip_form_fixture import trip_form
import pytest

from app.agents.graph_state import PlannerContext
from app.agents.planner_subgraph import parse_and_map_node
from app.schemas.planner.execution_plan import ExecutionPlan
from app.services.trip_extractor import extract_structured_trip_data


def proposal(message,cities):
    tasks=[dict(tool_name="search_hotels",description="Stay",arguments={"city":city}) for city in cities]
    state=dict(user_request=message,execution_plan=ExecutionPlan(),planner_context=PlannerContext(),
               llm_response=json.dumps({"tasks":tasks}))
    return parse_and_map_node(state,{"configurable":{}})


@pytest.mark.parametrize("location",["Kochi, Japan","Kochi Japan","Kochi, Kerala","Cambridge, Massachusetts, United States"])
def test_qualifier(location):
    goal="Hotels in "+location
    result=proposal(goal,[location.split(",")[0].split()[0]])
    full=location.replace("Kochi Japan","Kochi, Japan")
    plan=result["execution_plan"]
    assert result["validation_result"].valid
    assert {t.arguments["city"] for t in plan.tasks.values()}=={full}
    assert extract_structured_trip_data(goal,"",plan)["destinations"]==[full]


@pytest.mark.parametrize("goal,city",[("Hotels in Kochi, Japan","Goa"),("Hotels in Kochi, Japan and Kochi, India","Kochi"),
                                       ("Hotels in Kochi Japan","Kochi, India")])
def test_conflict(goal,city):
    assert not proposal(goal,[city])["validation_result"].valid


def test_identical_names():
    places=["Kochi, Japan","Kochi, India"]
    goal="Hotels in "+" and ".join(places)
    result=proposal(goal,places)
    assert result["validation_result"].valid
    plan=result["execution_plan"]
    assert [t.arguments["city"] for t in plan.tasks.values() if t.tool_name=="search_hotels"]==places
    assert extract_structured_trip_data(goal,"",plan)["destinations"]==places


from types import SimpleNamespace
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient
from app.core import operations as ops
from app.core.config import settings
from app.mcp.remote.manager import RemoteMCPClientManager as Manager
from app.services.requirements import qualify_chat

INITIALIZE = Manager.initialize
EXECUTE = Manager.execute_tool


@pytest.mark.parametrize("code,valid",[("KCZ",True),("COK",False)])
def test_airport(code,valid):
    task = SimpleNamespace(tool_name="search_flights",arguments={"arrival_iata":"COK"})
    message = f"Flights from Delhi, India to Kochi Japan ({code})"
    if valid:
        assert qualify_chat(message,[task])==["Kochi, Japan"]
        assert task.arguments=={"departure_iata":"DEL","arrival_iata":"KCZ"}
    else:
        with pytest.raises(ValueError):
            qualify_chat(message,[task])


@pytest.mark.parametrize("city",["Kochi","Goa"])
def test_compiled_country_and_followup(city):
    from app.agents.coordinator_agent import CoordinatorAgent
    from app.memory.conversation_memory import ConversationMemory
    from app.schemas.tool_result import ToolResult
    from langchain_core.messages import AIMessage
    graph = CoordinatorAgent()
    memory = ConversationMemory()
    seen = []
    def task(t,**kwargs):
        seen.append(t.arguments["city"])
        return ToolResult(success=True,data=[])
    plan = dict(tasks=[dict(description="Find sights",tool_name="search_places",arguments=dict(city=city))])
    graph.executor_router.execute = task
    graph.llm_client = Mock(invoke=lambda prompt: AIMessage(content="{}" if isinstance(prompt,str) else json.dumps(plan)))
    graph.responder.client = Mock()
    for message in ["Find sights in Kochi Japan","Add more sights there"]:
        result = graph.run_full(message,memory=memory)
        assert result["planner_context"].qualified_destinations==["Kochi, Japan"]
    assert seen==(["Kochi, Japan"]*2 if city=="Kochi" else [])


@pytest.fixture
def client(isolated_database,monkeypatch):
    from app import main
    monkeypatch.setattr(main,"_ensure_fli_running",lambda:False)
    with TestClient(main.app,raise_server_exceptions=False) as http:
        yield http


def test_slow_single_flight(client,monkeypatch):
    from app.api.v1.endpoints import health
    from app.database import engine
    release = Event()
    check = Mock(side_effect=lambda e:release.wait(5))
    monkeypatch.setattr(health,"READINESS_SECONDS",.1)
    monkeypatch.setattr(engine,"verify",check)
    try:
        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(lambda _: client.get("/ready"),range(8)))
        assert all(r.status_code==503 and r.json()=={"status":"unavailable"} for r in replies)
        assert client.get("/health").status_code==200
        check.assert_called_once()
    finally:
        release.set()


def test_real_pool_exhaustion(client,monkeypatch):
    from app.api.v1.endpoints import health
    monkeypatch.setattr(health,"READINESS_SECONDS",.15)
    engine = client.app.state.service.engine
    connections = [engine.connect() for _ in range(engine.pool.size())]
    try:
        start = time.monotonic()
        assert client.get("/ready").status_code==503
        assert time.monotonic()-start < 2
    finally:
        for c in connections:
            c.close()
    assert client.get("/ready").status_code==200


def test_admission_delay(client,monkeypatch):
    service = client.app.state.service
    headers = {"Authorization":"Bearer "+client.post("/api/v1/session").json()["token"]}
    service.seconds = .15
    run = Mock()
    monkeypatch.setattr(service.coordinator,"run_full",run)
    with service.lock:
        response = client.post("/api/v1/trips",headers=headers,json=trip_form("Paris"))
    assert response.status_code==504
    assert not service.active
    run.assert_not_called()


@pytest.fixture
def limits(monkeypatch):
    windows = ops.AttemptWindows()
    windows.limits.update(model=2,travel=1)
    monkeypatch.setattr(ops,"attempts",windows)
    return windows


def test_atomic_independent_limits(limits):
    def attempt(category):
        try:
            limits.charge(category)
            return category
        except ops.QuotaExceeded:
            return None
    with ThreadPoolExecutor(12) as pool:
        values = list(pool.map(attempt,["model","travel"]*100))
    assert values.count("model")==2 and values.count("travel")==1


def test_replan_fallback(limits):
    from app.core.llm import Models, call
    first, second = Mock(), Mock()
    first.invoke.side_effect = ConnectionError()
    second.invoke.return_value = SimpleNamespace(content="ok")
    models = Models("groq",[("a",first),("b",second)])
    call(models,"planner","test")
    with pytest.raises(ops.QuotaExceeded):
        call(models,"replanner","test")
    first.invoke.assert_called_once()
    second.invoke.assert_called_once()


def test_suppressed_quota_is_429(client,monkeypatch,limits):
    def run(**kwargs):
        ops.travel_attempt("geoapify")
        try:
            ops.travel_attempt("geoapify")
        except ops.QuotaExceeded:
            return dict(final_response="No results")
    monkeypatch.setattr(client.app.state.service.coordinator,"run_full",run)
    headers = {"Authorization":"Bearer "+client.post("/api/v1/session").json()["token"]}
    response = client.post("/api/v1/trips",headers=headers,json=trip_form("Paris"))
    assert response.status_code==429 and response.json()["code"]=="rate_limit"


@pytest.mark.asyncio
async def test_production_discovery_refresh_respects_partial_policy(monkeypatch):
    from app.core.provider_limits import limits, usage

    monkeypatch.setattr(limits, "production", True)
    monkeypatch.setattr(limits, "config", {
        name: {"rpm": 4, "credits": 2, "cost": 1} for name in ("fli", "octotrip")
    })
    mgr = object.__new__(Manager)
    mgr._init_state()
    calls = []

    async def get_tools(server_name):
        calls.append(server_name)
        return [SimpleNamespace(name=server_name + "_search")]

    servers = ("maqami", "fli", "flight_octotrip", "apify")
    mgr._build_client = lambda: SimpleNamespace(connections=dict.fromkeys(servers), get_tools=get_tools)
    try:
        await INITIALIZE(mgr)
        assert sorted(calls) == ["fli", "flight_octotrip"]
        assert mgr.check_health()["providers"]["maqami"]["status"] == "degraded"
        assert mgr._refresh > time.monotonic() + 500  # No fast polling for omitted rules.
        counter = usage.set({"calls": 0})
        flag = ops.quota_event.set(Event())
        try:
            mgr._refresh = time.monotonic() - 1
            await INITIALIZE(mgr)
            assert not ops.quota_event.get().is_set()
            assert usage.get()["calls"] == 2
            assert limits.spent == {"fli": 2, "octotrip": 2}
            assert set(mgr._tools_cache) == {"fli_search", "flight_octotrip_search"}

            # A configured provider exhausting its credits must still stop the plan.
            mgr._refresh = time.monotonic() - 1
            await INITIALIZE(mgr)
            assert ops.quota_event.get().is_set()
            assert len(calls) == 4
            ops.quota_event.get().clear()
            with pytest.raises(ops.QuotaExceeded):
                limits.reserve("apify")
            assert ops.quota_event.get().is_set()
        finally:
            ops.quota_event.reset(flag)
            usage.reset(counter)
    finally:
        await mgr.close()


@pytest.mark.asyncio
async def test_disable_discovery_and_cached_alias(monkeypatch):
    mgr = object.__new__(Manager)
    mgr._init_state()
    tool = SimpleNamespace(name="fli_search_flights",args_schema={},ainvoke=AsyncMock())
    get = AsyncMock(return_value=[])
    mgr._build_client = lambda: SimpleNamespace(connections={"fli":{},"flight_octotrip":{}},get_tools=get)
    assert settings.provider_enabled("fli") and settings.provider_enabled("flight_octotrip")
    monkeypatch.setattr(settings,"disabled_providers",frozenset({"fli","octotrip","geoapify","apify","hasdata"}))
    try:
        await INITIALIZE(mgr)
        get.assert_not_called()
        mgr._tools_cache[tool.name] = tool
        for name in ("search_flights",tool.name,"octotrip_search"):
            assert not EXECUTE(mgr,"flight_agent",name,{})["success"]
        assert not (await mgr.aexecute_tool("flight_agent","search_flights",{}))["success"]
        tool.ainvoke.assert_not_called()
        for name in ("geoapify","apify","hasdata"):
            with pytest.raises(ValueError):
                ops.travel_attempt(name)
    finally:
        await mgr.close()


@pytest.mark.asyncio
async def test_retry_charged_before_invocation(limits):
    mgr = object.__new__(Manager)
    mgr._init_state()
    tool = SimpleNamespace(name="fli_search_flights",args_schema={},ainvoke=AsyncMock(side_effect=ValueError("PRIVATE")))
    mgr._tools_cache[tool.name] = tool
    first = await mgr.aexecute_tool("flight_agent","search_flights",{})
    second = await mgr.aexecute_tool("flight_agent",tool.name,{})
    assert not first["success"] and "PRIVATE" not in str(first)
    assert second["code"]=="rate_limit"
    tool.ainvoke.assert_awaited_once()


def test_alternate_airport_and_region_form():
    from app.api.v1.endpoints.trips import CreateTripRequest
    from app.services.requirements import constrain, cities_for
    facts = CreateTripRequest(destination="Goa, India (GOX)",start_date="2027-03-01").model_dump(mode="json")
    args = {}
    constrain("search_flights",args,facts)
    assert args["arrival_iata"]=="GOX"
    assert cities_for("Kochi, Kerala")==["Kochi, Kerala"]
    assert cities_for("Kochi Japan")==["Kochi, Japan"]


def test_explicit_iata_without_country():
    task = SimpleNamespace(tool_name="search_flights",arguments={})
    qualify_chat("Flights from Delhi DEL to Kochi (KCZ)",[task])
    assert task.arguments=={"departure_iata":"DEL","arrival_iata":"KCZ"}
