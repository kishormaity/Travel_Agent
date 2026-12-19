"""Manual planner-only smoke test. Requires new authorization for each run."""
import json
import os
from pathlib import Path


def main():
    if os.getenv("APPROVED_H_PLANNER_ONLY") != "4":
        raise SystemExit("Explicit approval required")
    for key in ("LANGCHAIN_TRACING_V2","LANGSMITH_TRACING","LANGCHAIN_TRACING"):
        os.environ[key] = "false"
    import httpx
    from langchain_groq import ChatGroq
    from app.agents.planner_subgraph import build_prompt_node, query_llm_node, parse_and_map_node
    from app.agents.graph_nodes import plan_validator_node
    from app.core.llm import settings, Models, TRACE, estimate
    from app.schemas.planner.execution_plan import ExecutionPlan
    from app.schemas.planner.planner_response import PlannerResponse

    name = "openai/gpt-oss-120b"
    assert settings.model_provider=="groq" and settings.model_name==name
    tests = [
        ("Search return flights from Delhi DEL to Bengaluru BLR March 1 to March 5, 2027 for 2 adults.",
         "search_flights",dict(departure_iata="DEL",arrival_iata="BLR",flight_date="2027-03-01",return_date="2027-03-05",adults=2)),
        ("Find hotels in Kochi, Japan for two adults from 2027-03-01 to 2027-03-05.",
         "search_hotels",dict(city="Kochi, Japan",check_in_date="2027-03-01",check_out_date="2027-03-05",adults=2)),
        ("Convert USD 100 to INR.","convert_currency",dict(amount=100,from_currency="USD",to_currency="INR")),
        ("Find hotels and attractions in Paris, France from 2027-03-01 to 2027-03-05.",
         "search_hotels",dict(city="Paris, France",check_in_date="2027-03-01",check_out_date="2027-03-05"))]
    path = Path("evals/results/live_h.json")
    results = []
    with httpx.Client(follow_redirects=False,trust_env=False,timeout=45) as http:
        client = ChatGroq(model=name,api_key=settings.groq_api_key,temperature=0,max_retries=0,
                          base_url="https://api.groq.com",http_client=http)
        config = {"configurable":{"llm_client":Models("groq",[(name,client)])}}
        for goal, tool, expected in tests:
            row = dict(goal=goal,attempts=[],request_id=f"phase-h-{len(results)+1}")
            results.append(row)
            state = dict(user_request=goal,execution_plan=ExecutionPlan())
            state.update(build_prompt_node(state))
            token = TRACE.set(row)
            try:
                if estimate(state["prompt_messages"]) > 12000:
                    raise ValueError()
                state.update(query_llm_node(state,config))
                proposal = PlannerResponse.model_validate_json(state["llm_response"])
                row["tasks"] = proposal.model_dump()["tasks"]
                out = parse_and_map_node(state,config)
                row["valid"] = plan_validator_node(out,config)["validation_result"].valid
                row["matched"] = row["valid"] and any(t.tool_name==tool and all(
                    t.arguments.get(k)==v for k,v in expected.items()) for t in proposal.tasks)
                if tool=="search_hotels" and expected.get("city")=="Paris, France" and row["valid"]:
                    from app.schemas.tool_result import ToolResult
                    from app.services.trip_extractor import extract_structured_trip_data
                    for task in out["execution_plan"].tasks.values():
                        if task.tool_name=="search_places":
                            task.status="completed"
                            task.result=ToolResult(success=True,data=[{"name":"Synthetic","city":"Paris, France"}])
                        else:
                            task.status="failed"
                            task.error="Synthetic unavailable"
                    row["synthetic_outcome"]=extract_structured_trip_data(goal,"",out["execution_plan"])["status"]
            except Exception as error:
                row.update(error=type(error).__name__,status=getattr(error,"status_code",None))
            finally:
                TRACE.reset(token)
                path.write_text(json.dumps(results,indent=2))
            print(row["request_id"],row.get("matched"),row.get("error"),row.get("status"))
            if row.get("error") and not any(a["outcome"]=="success" for a in row["attempts"]):
                break


if __name__ == "__main__":
    main()
