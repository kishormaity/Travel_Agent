import json
from unittest.mock import Mock
import pytest
from langchain_core.messages import AIMessage, SystemMessage
from app.agents.graph_nodes import extract_preferences_and_constraints
from app.agents.graph_state import PlannerContext
from app.agents.planner_subgraph import build_prompt_node, parse_and_map_node
from app.schemas.planner.execution_plan import ExecutionPlan
from app.schemas.planner.task import Task, TaskStatus

pytestmark = pytest.mark.usefixtures("offline_attempts")


def test_fli_secrets(monkeypatch):
    from app import main
    for key in ["WAYFARER_DATABASE_URL","WAYFARER_SESSION_SECRET","PGPASSWORD","GROQ_API_KEY","WAYFARER_TEST_DATABASE_URL"]:
        monkeypatch.setenv(key,"SYNTHETIC_PRIVATE")
    popen = Mock()
    monkeypatch.setattr(main, "_fli_proc", None)
    monkeypatch.setattr(main.subprocess, "Popen", popen)
    monkeypatch.setattr(main.requests,"get",Mock(side_effect=[Mock(status_code=503),Mock(status_code=200)]))
    main._ensure_fli_running()
    env = popen.call_args.kwargs["env"]
    assert "SYNTHETIC_PRIVATE" not in env.values()
    assert env["PYTHON_DOTENV_DISABLED"] == "1"


def test_prompt_roles():
    task = Task(id=1,description="HOTEL_INJECTION",tool_name="search_places",arguments={"city":"Jaipur"},
                status=TaskStatus.COMPLETED,result=[{"name":"UNTRUSTED_PLACE"}])
    messages = build_prompt_node(dict(user_request="CURRENT_INPUT",replan_count=1,
        execution_plan=ExecutionPlan(tasks={1:task}),
        planner_context=PlannerContext(conversation_summary="HISTORY_MARKER")))["prompt_messages"]
    privileged = " ".join(m.content for m in messages if isinstance(m,SystemMessage))
    for marker in ("HOTEL_INJECTION","HISTORY_MARKER","UNTRUSTED_PLACE","CURRENT_INPUT"):
        assert marker not in privileged


def test_extraction_failure():
    client=Mock()
    client.invoke.side_effect=ValueError("private")
    assert extract_preferences_and_constraints("missing",client,"fake")[2].currency is None


def test_invalid_dependency():
    obj={"tasks":[dict(description="weather",tool_name="get_current_weather",arguments={"city":"Goa"},depends_on=["2"])]}
    out=parse_and_map_node(dict(execution_plan=ExecutionPlan(),llm_response=json.dumps(obj)),{"configurable":{}})
    assert not out["validation_result"].valid


def test_no_unsupported_claims():
    from app.agents.response_agent import ResponseAgent
    agent=ResponseAgent()
    agent.client=Mock()
    agent.client.invoke.return_value=AIMessage(content="Booked flight XX419 for USD 23 with five stars")
    result=agent.generate_response("Plan",ExecutionPlan())
    assert "XX419" not in result and "Booked" not in result


def test_generated_short_window_is_not_a_user_requirement():
    from app.api.v1.endpoints.trips import CreateTripRequest
    from app.services.trip_extractor import extract_structured_trip_data
    form=CreateTripRequest(destination="Jaipur",start_date="2027-03-01",end_date="2027-03-05",trip_type="roundtrip")
    stay=dict(city="Jaipur",check_in_date="2027-03-01",check_out_date="2027-03-03")
    task=Task(id=1,description="stay",tool_name="search_hotels",arguments=stay,status=TaskStatus.COMPLETED,
        result=[dict(stay,total_price=7600,currency="INR",room_scope="all_rooms",price_source="retrieved")])
    data=extract_structured_trip_data("Jaipur","plan",ExecutionPlan(tasks={1:task}),form=form)
    assert data["budget"]["categories"][1]["provenance"]=="partial"

from app.core.llm import Models, TRACE, call
from app.memory import ConversationMemory
from app.services.requirements import revise, constrain, validate_arguments
from app.api.v1.endpoints.trips import CreateTripRequest


@pytest.mark.parametrize("status",[400,401,403,404,422])
def test_permanent(status):
    first,second=Mock(),Mock()
    error=ValueError()
    error.status_code=status
    first.invoke.side_effect=error
    with pytest.raises(ValueError):
        call(Models("groq",[("primary",first),("other",second)]),"planner","JSON")
    second.invoke.assert_not_called()


@pytest.mark.parametrize("status",[429,500,503])
def test_fallback(status):
    first,second=Mock(),Mock()
    error=ValueError()
    error.status_code=status
    first.invoke.side_effect=error
    second.invoke.return_value=AIMessage(content="{}",response_metadata={"model_name":"actual",
        "token_usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}})
    trace=dict(request_id="r",attempts=[])
    token=TRACE.set(trace)
    try:
        call(Models("groq",[("openai/gpt-oss-120b",first),("unknown",second)]),"planner","JSON")
    finally:
        TRACE.reset(token)
    a,b=trace["attempts"]
    assert a["logical_id"]==b["logical_id"] and a["total_tokens"] is None
    assert first.invoke.call_args.kwargs["response_format"]=={"type":"json_object"}
    assert "response_format" not in second.invoke.call_args.kwargs
    assert b["model"]=="actual" and b["strategy"]=="prompt_json" and b["fallback"]
    assert (b["input_tokens"],b["output_tokens"],b["total_tokens"])==(10,3,13)


@pytest.mark.parametrize("raw",["bad","null","{}",'{"tasks":[],"unexpected":true}',None])
def test_invalid_schema(raw):
    out=parse_and_map_node(dict(llm_response=raw,execution_plan=ExecutionPlan(request_id="r")),{"configurable":{}})
    assert not out["validation_result"].valid and out["execution_plan"].request_id=="r"


def test_summary_boundary():
    memory=ConversationMemory()
    fake=Mock()
    fake.invoke.return_value=AIMessage(content="First summary")
    for i in range(24):
        memory.add_user_message(str(i)*110)
    assert memory.get_conversation_summary(fake)=="First summary"
    memory.add_user_message("x"*45000+" NEW")
    memory.trim()
    assert memory.get_conversation_summary(fake).endswith("NEW") and memory.summarized_up_to==23
    with pytest.raises(ValueError):
        call(fake,"planner","z"*45000)
    assert fake.invoke.call_count==1
    memory.messages[-1].content="z"*2000
    fake.invoke.side_effect=TimeoutError()
    memory.get_conversation_summary(fake)
    assert memory.summarized_up_to==23 and memory.summary=="First summary"


def test_form_precedence():
    from app.agents.graph_nodes import load_memory_node
    m=ConversationMemory()
    m.requirements=CreateTripRequest(destination="Paris",currency="EUR",budget=700,adults=2,
        trip_type="oneway",start_date="2027-03-01",cabin_class="FIRST").model_dump(mode="json")
    fake=Mock()
    fake.invoke.return_value=AIMessage(content="broken")
    ctx=load_memory_node({"user_request":"update"},{"configurable":{"conversation_memory":m,"llm_client":fake}})["planner_context"]
    assert ctx.extraction=="failed" and ctx.constraints.currency=="EUR" and ctx.constraints.max_budget==700
    args={"return_date":"2027-03-02","currency":"INR","adults":8}
    constrain("search_flights",args,ctx.requirements)
    assert "return_date" not in args and args["currency"]=="EUR" and args["adults"]==2
    assert args["cabin_class"]=="FIRST" and args["flight_date"]=="2027-03-01"
    assert revise(m.requirements,"3 adults and 5 adults")[1]=="conflict"
    assert revise(m.requirements,"currency to USD")[0]["budget"] is None


@pytest.mark.parametrize("tool,args",[("get_route",dict(origin="A",destination="B",mode="train")),
    ("search_hotels",dict(city="Delhi",rooms=False)),("search_places",dict(city="A",payment=True)),
    ("convert_currency",dict(amount=-1,from_currency="USD",to_currency="INR"))])
def test_arguments(tool,args):
    with pytest.raises(ValueError):
        validate_arguments(tool,args)


def test_untrusted_content_never_reaches_recommendation():
    from app.agents.response_agent import ResponseAgent
    agent=ResponseAgent()
    agent.client=Mock()
    agent.client.invoke.return_value=AIMessage(content='{"advice":"book now for USD 100"}')
    rows=[dict(name="MALICIOUS",description="X"*100000,rating=5)]
    task=Task(id=1,description="Test",tool_name="search_hotels",status=TaskStatus.COMPLETED,result=rows)
    text=agent.generate_response("plan",ExecutionPlan(tasks={1:task}))
    assert "100" not in text and "5" not in text and "unverified" in text
    assert "MALICIOUS" not in str(agent.client.invoke.call_args) and len(str(agent.client.invoke.call_args))<1000


def test_missing_dates_and_destination_conflict():
    facts=CreateTripRequest(destination="Paris, France").model_dump(mode="json")
    with pytest.raises(ValueError):
        constrain("search_flights",{"flight_date":"2028-01-01"},facts)
    args=dict(city="Paris",check_in_date="2027-04-01",check_out_date="2027-04-02")
    constrain("search_hotels",args,facts)
    assert not args.get("check_in_date") and not args.get("check_out_date")
    assert revise(facts,"change to business class for 2 adults")[0]["destination"]=="Paris, France"
    assert revise(facts,"change to 3 adults")[0]["destination"]=="Paris, France"


def test_independent_prompt_context():
    from app.agents.graph_nodes import load_memory_node
    m=ConversationMemory()
    m.add_user_message("PRIVATE_OLD")
    m.source="independent"
    ctx=load_memory_node({"user_request":"Independent request for Paris"},
        {"configurable":{"conversation_memory":m,"llm_client":Mock()}})["planner_context"]
    assert "PRIVATE_OLD" not in ctx.conversation_summary


def test_large_current_request_prioritized():
    from app.core.llm import estimate
    msg=chr(0x1f332)*4000
    prompts=build_prompt_node(dict(user_request=msg,planner_context=PlannerContext(
        conversation_summary=chr(0x1f332)*6000)))["prompt_messages"]
    assert estimate(prompts)+4096<=48000 and msg in prompts[-1].content


def test_seasonal_estimate_keeps_archive_date():
    from app.agents.response_agent import ResponseAgent
    agent=ResponseAgent()
    agent.client=Mock()
    weather=dict(data_type="seasonal_estimate",daily_forecast=[
        dict(date="2027-06-04",data_type="seasonal_estimate",source_date="2026-06-04")])
    task=Task(id=1,description="weather",tool_name="get_current_weather",
              status=TaskStatus.COMPLETED,result=weather)
    result=agent.generate_response("weather",ExecutionPlan(tasks={1:task}))
    assert "seasonal estimate" in result and "2026-06-04" in result and "forecast" not in result


def test_summary_failure_preserves_constraints_after_trim():
    m=ConversationMemory()
    m.requirements={"budget":1200,"currency":"EUR"}
    for i in range(60):
        m.add_user_message("message "*100+str(i))
        m.trim()
    client=Mock()
    client.invoke.side_effect=TimeoutError()
    assert m.get_conversation_summary(client).endswith("59")
    assert len(m.messages)==24 and m.requirements["currency"]=="EUR" and m.summarized_up_to==0


def test_actual_usage_metadata():
    fake=Mock()
    fake.invoke.return_value=AIMessage(content="{}",usage_metadata={"input_tokens":7,"output_tokens":5,"total_tokens":12})
    trace={"request_id":"request","attempts":[]}
    token=TRACE.set(trace)
    try:
        call(Models("groq",[("openai/gpt-oss-120b",fake)]),"planner","JSON")
    finally:
        TRACE.reset(token)
    event=trace["attempts"][0]
    assert event["total_tokens"]==12 and event["input_tokens"]==7 and event["estimated_input"]!=7
    assert event["request_id"]=="request" and "JSON" not in str(event)
