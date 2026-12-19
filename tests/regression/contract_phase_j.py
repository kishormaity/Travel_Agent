"""Offline contract snapshot generated exclusively from synthetic records."""
from pathlib import Path
from datetime import datetime, timezone
import json

from app.api.v1.endpoints.trips import CreateTripRequest, TripResponse, trip_goal
from app.schemas.planner.execution_plan import ExecutionPlan
from app.schemas.planner.task import Task
from app.schemas.tool_result import ToolResult
from app.schemas.travel import Capability, FlightOffer, HotelOffer, Experience, Transportation, Outcome
from app.services.trip_extractor import extract_structured_trip_data


def test_contract_snapshot(offline_attempts):
    form = CreateTripRequest(destination="Goa",start_date="2027-03-01",days=3,adults=2,
                             rooms=1,trip_type="oneway",budget=45000)
    common = dict(provider="synthetic",currency="INR",fees_included=True,available=True,
                  price_source="retrieved",retrieved_at="2026-12-18T00:00:00Z",expires_at="2027-03-01T00:00:00Z")
    rows = {
        "search_flights":[dict(common,origin="DEL",destination="GOI",airline="Fixture",
                               departure_date="2027-03-01",arrival_date="2027-03-01",arrival_time="08:00",
                               passenger_count=2,price=6500,fare_scope="group",journey_scope="one_way")],
        "search_hotels":[dict(common,name="Test Inn",city="Goa",capacity=2,occupancy_confirmed=True,
                              check_in_date="2027-03-01",check_out_date="2027-03-03",transport_cost=500,
                              check_in_time="10:00",check_out_time="11:00",room_scope="per_room",price_per_night=2000)],
        "search_places":[dict(name="Museum",city="Goa",opens="09:00",closes="17:00",duration_minutes=60)],
        "get_route":[dict(origin=a,destination=b,duration_minutes=t) for a,b,t in
                     [("Test Inn","Museum",10),("Museum","Test Inn",25)]],
    }
    tasks = {i:Task(id=i,description="Synthetic",tool_name=name,status="completed",arguments={},
                    result=ToolResult(success=True,data=data)) for i,(name,data) in enumerate(rows.items(),1)}
    value = extract_structured_trip_data(trip_goal(form),"Offline",ExecutionPlan(tasks=tasks),
                                         trip_id="trip-"+"0"*32,form=form)
    if datetime.now(timezone.utc)<datetime(2027,3,1,tzinfo=timezone.utc):
        assert value["planning"]["stays"][0]["minutes"]==35
        assert value["budget"]["is_within_budget"] is True
    else:
        assert value["budget"]["estimated_total"] is None
    path=Path("docs/implementation/phase_J")
    (path/"api_example.json").write_text(json.dumps(value,indent=2)+"\n")
    schema={t.__name__:t.model_json_schema() for t in
            [TripResponse,Capability,FlightOffer,HotelOffer,Experience,Transportation]}
    schema["outcomes"]=[s.value for s in Outcome]
    (path/"api_contracts.json").write_text(json.dumps(schema,indent=2)+"\n")
