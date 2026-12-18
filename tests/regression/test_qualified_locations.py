import json
from unittest.mock import Mock

import httpx
import pytest

from app.agents.graph_state import PlannerContext
from app.agents.planner_subgraph import parse_and_map_node
from app.api.v1.endpoints.trips import CreateTripRequest
from app.schemas.planner.execution_plan import ExecutionPlan
from app.services.request_normalizer import resolve_airport_code
from app.services.requirements import cities_for, constrain
from app.services.trip_extractor import extract_structured_trip_data
from app.tools import hotels


def facts(city):
    return CreateTripRequest(destination=city, start_date="2027-01-01", days=4).model_dump(mode="json")


@pytest.mark.parametrize("city,airport", [
    ("Kochi, Japan","KCZ"),("Kochi, India","COK"),("Paris, France","CDG"),
    ("Cambridge, United Kingdom","CBG"),("Cambridge, Massachusetts, United States",None)])
def test_country(city, airport):
    args={"city":city}
    constrain("search_hotels",args,facts(city))
    assert args["city"]==city
    assert resolve_airport_code(city)==airport
    flight={"arrival_iata":"COK" if airport!="COK" else "KCZ"}
    if airport:
        constrain("search_flights",flight,facts(city))
        assert flight["arrival_iata"]==airport
    else:
        with pytest.raises(ValueError):
            constrain("search_flights",flight,facts(city))


def test_multi_and_unresolved():
    for sep in ("; ",", "):
        assert cities_for("Kochi, Japan"+sep+"Paris, France")==["Kochi, Japan","Paris, France"]
    with pytest.raises(ValueError):
        constrain("search_flights",{"arrival_iata":"COK"},facts("Unknownville, Japan"))
    assert resolve_airport_code("Kochi, Japan (COK)") is None


def test_qualified_graph_and_provider(monkeypatch):
    city="Kochi, Japan"
    task=dict(description="Stay",tool_name="search_hotels",arguments={"city":city})
    flight=dict(description="Fly",tool_name="search_flights",arguments={"arrival_iata":"KCZ"})
    state=dict(user_request="Target Destination: Kochi, Japan",execution_plan=ExecutionPlan(),
               planner_context=PlannerContext(requirements=facts(city)),llm_response=json.dumps({"tasks":[task,flight]}))
    plan=parse_and_map_node(state,{"configurable":{}})["execution_plan"]
    assert plan.tasks[2].arguments["arrival_iata"]=="KCZ"
    assert [t.arguments["city"] for t in plan.tasks.values() if t.tool_name=="search_places"]==[city]
    features=[dict(properties=dict(city="Kochi",country="Japan",country_code="jp",lat=33,lon=133))]
    monkeypatch.setattr(httpx.Client,"get",Mock(return_value=httpx.Response(200,json={"features":features},
                        request=httpx.Request("GET","https://example.invalid"))))
    monkeypatch.setattr(hotels._places_service.geocoding_service,"_cache",{})
    monkeypatch.setattr(hotels.settings,"hasdata_api_key","fixture")
    m=Mock(return_value={"success":True,"data":{"json":{"properties":[{"name":"Inn"}]}}})
    monkeypatch.setattr(hotels.remote_mcp_manager,"execute_tool",m)
    stay=plan.tasks[1]
    stay.result=hotels.search_hotels.invoke(stay.arguments)
    stay.status="completed"
    assert m.call_args.kwargs["arguments"]["q"]==city
    trip=extract_structured_trip_data("Trip","",plan,form=CreateTripRequest(**facts(city)))
    assert trip["destinations"]==[city] and trip["hotels"][0]["city"]==city


def test_live_kochi_proposal_replay():
    from pathlib import Path
    sample=json.loads(Path("evals/results/live_h.json").read_text())[1]
    assert sample["tasks"][0]["arguments"]["city"]=="Kochi"
    state=dict(user_request=sample["goal"],execution_plan=ExecutionPlan(),planner_context=PlannerContext(),
               llm_response=json.dumps({"tasks":sample["tasks"]}))
    result=parse_and_map_node(state,{"configurable":{}})
    assert result["validation_result"].valid
    assert {t.arguments["city"] for t in result["execution_plan"].tasks.values()}=={"Kochi, Japan"}
