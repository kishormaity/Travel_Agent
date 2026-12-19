"""Run with pytest under the offline guard against disposable PostgreSQL."""
import asyncio
import json
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from app.agents.flight.agent import FlightAgent
from app.agents.graph_nodes import scheduler_node, plan_validator_node
from app.agents.graph_state import ExecutionPlan
from app.agents.coordinator_agent import CoordinatorAgent
from app.schemas.planner.task import Task
from app.schemas.tool_result import ToolResult
from app.database.engine import connect, transaction
from app.mcp.remote.manager import RemoteMCPClientManager
from app.services.geocoding_service import GeocodingService
from evals.run import DATA, execute
from langchain_core.messages import AIMessage
from sqlalchemy import text


@pytest.mark.usefixtures("offline_attempts")
def test_profile(isolated_database,monkeypatch):
    samples={}
    def bench(name,fn):
        for _ in range(2):
            fn()
        times=[]
        for _ in range(20):
            before=time.perf_counter()
            fn()
            times.append(round((time.perf_counter()-before)*1000,3))
        samples[name]=dict(median=round(median(times),3),p95=sorted(times)[18],raw=times)

    graph=CoordinatorAgent()
    tasks=[dict(tool_name="search_places",description="visit",arguments={"city":city}) for city in ("Paris","Agra")]
    def model(prompt):
        if isinstance(prompt,str):
            return AIMessage(content="{}")
        time.sleep(.005)
        return AIMessage(content=json.dumps({"tasks":tasks}))
    def provider(*args,**kwargs):
        time.sleep(.02)
        return ToolResult(success=True,data=[dict(name="Museum")])
    from unittest.mock import Mock
    graph.llm_client=Mock(invoke=model)
    graph.responder.client=Mock(invoke=model)
    graph.executor_router.execute=provider
    from app.memory import ConversationMemory
    def request(i=0):
        result=graph.run_full("Paris and Agra",thread_id=str(i),memory=ConversationMemory())
        assert len(result["execution_plan"].tasks)==2
        assert all(t.status=="completed" for t in result["execution_plan"].tasks.values())
    state=dict(execution_plan=ExecutionPlan(tasks={i:Task(id=i,**t) for i,t in enumerate(tasks,1)}))
    from app.agents.planner_subgraph import build_prompt_node,query_llm_node
    bench("planner",lambda:query_llm_node(build_prompt_node(dict(user_request="Paris and Agra")),
                                          {"configurable":{"llm_client":graph.llm_client}}))
    bench("validation",lambda:plan_validator_node(state,{}))
    bench("schedule",lambda:scheduler_node(state,{}))
    bench("response",lambda:graph.responder.generate_response("Paris",state["execution_plan"]))
    bench("graph",request)
    with ThreadPoolExecutor(2) as pool:
        bench("two_requests",lambda:list(pool.map(request,[1,2])))
    agent=FlightAgent()
    def leg(**kw):
        time.sleep(.04)
        return SimpleNamespace(success=True, flights=[],summary="",data={})
    agent.execute=leg
    bench("legs",lambda:agent.execute_separate_roundtrip_legs("DEL","BLR","2027-01-01","2027-01-05"))
    for id in ("rate","recover","currency"):
        case=next(c for c in DATA["cases"] if c["id"]==id)
        bench(id,lambda:execute(case))
    db=connect()
    try:
        def sql():
            with transaction(db) as conn:
                assert conn.scalar(text("SELECT 1"))==1
        bench("db",sql)
    finally:
        db.dispose()
    mgr=object.__new__(RemoteMCPClientManager)
    mgr._init_state()
    async def discover(server_name):
        await asyncio.sleep(.01)
        return []
    mgr._build_client=lambda:SimpleNamespace(connections=dict(a={},b={},c={}),get_tools=discover)
    async def invoke(args):
        await asyncio.sleep(.005)
        return []
    async def setup():
        await mgr.close()
        await RemoteMCPClientManager.initialize(mgr)
    # Restore the real lifecycle method for this fake client only.
    with patch.object(RemoteMCPClientManager,"initialize",REAL_INIT):
        bench("discovery",lambda:asyncio.run(setup()))
        mgr._tools_cache={"fli_search_flights":SimpleNamespace(name="fli_search_flights",args_schema={"type":"object"},ainvoke=invoke)}
        def remote():
            assert REAL_EXECUTE(mgr,"flight_agent","fli_search_flights",{})["success"]
        bench("mcp",remote)
        asyncio.run(mgr.close())
    geo=GeocodingService()
    bench("canonical_location",lambda:geo.get_coordinates("Kochi, India"))
    tracemalloc.start()
    request()
    peak=tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print("BENCHMARK",json.dumps(dict(milliseconds=samples,graph_peak_python_bytes=peak)))

REAL_EXECUTE=RemoteMCPClientManager.execute_tool
REAL_INIT=RemoteMCPClientManager.initialize
