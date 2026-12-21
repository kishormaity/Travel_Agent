"""Loopback-only synthetic coordinator launched by tests/browser.mjs."""
import os
import time
from datetime import datetime, timezone, timedelta
import json
import sys
import threading
from types import SimpleNamespace as Row
from sqlalchemy.engine import make_url

url = make_url(os.environ.pop("WAYFARER_TEST_DATABASE_URL"))
if url.host != "127.0.0.1" or url.database != "wayfarer_test" or url.query:
    raise ValueError("Loopback test database required")
secret = os.environ.pop("WF_BROWSER_SECRET")
from unittest.mock import AsyncMock

for key in list(os.environ):
    if key.startswith("WAYFARER_") or key.endswith(("_API_KEY", "_TOKEN")):
        del os.environ[key]
os.environ.update(WAYFARER_SESSION_SECRET=secret, WAYFARER_DATABASE_URL=url.render_as_string(hide_password=False),
                  LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false", PYTHON_DOTENV_DISABLED="1", WAYFARER_ENV="development",
                  WAYFARER_ORIGINS="http://127.0.0.1:13003")
import uvicorn
import app.main as main
from app.mcp.remote import remote_mcp_manager
from app.services.orchestration import Orchestrator


class Synthetic:
    def __init__(self):
        self.threads = set()

    def run_full(self, user_goal, thread_id, on_progress, **kwargs):
        if on_progress:
            assert thread_id in self.threads
            on_progress(Row(task_id=1, worker_id=1, status=Row(value="running"),
                            retry_count=0, execution_time=0.1))
            time.sleep(2 if "slow" in user_goal else 0.7)
            text = "Updated Jaipur suggestions" if "slow" not in user_goal else "Stale response"
        else:
            assert thread_id not in self.threads
            self.threads.add(thread_id)
            time.sleep(0.3)
            text = "Independent plan" if "second" in user_goal else "Initial Jaipur suggestions"
        if "broken" in user_goal:
            raise RuntimeError("private fixture detail")
        rows = {
            "search_flights": [dict(airline="Demo Air", price=4500, currency="INR",
                                     price_source="retrieved", fare_scope="unknown", journey_scope="one_way")],
            "search_hotels": [dict(name="Garden Inn", city="Jaipur", price_per_night=None,
                                   room_scope="unknown", price_source="unavailable")],
            "search_places": [dict(name="Amber Fort", rating=None, fame_score=9)],
            "get_current_weather": [dict(city="Jaipur", data_type="seasonal_estimate",
                daily_forecast=[dict(date="2027-03-01", source_date="2026-03-01",
                                     data_type="seasonal_estimate", temp_max_c=24)])],
        }
        if "empty" in user_goal:
            rows = {"search_hotels": []}
        if "complete" in user_goal:
            assert "One" in user_goal or "one" in user_goal
            rows["search_flights"][0].update(fare_scope="group", direction="outbound")
            if "complete dated" in user_goal:
                assert "starting 2027-03-01" in user_goal
                now = datetime.now(timezone.utc)
                for key in ("search_flights","search_hotels"):
                    rows[key][0].update(retrieved_at=now.isoformat(),expires_at=(now+timedelta(minutes=10)).isoformat(),
                                        fees_included=True,available=True,provider="Synthetic")
                rows["search_flights"][0].update(departure_date="2027-03-01",arrival_date="2027-03-01",
                                                  arrival_time="08:00",passenger_count=1)
                rows["search_hotels"][0].update(capacity=2,occupancy_confirmed=True,transport_cost=100,
                                                check_in_time="10:00",check_out_time="11:00")
                rows["search_places"][0].update(city="Jaipur",opens="09:00",closes="17:00",duration_minutes=60)
                rows["get_route"]=[dict(origin="Garden Inn",destination="Amber Fort",duration_minutes=20),
                                   dict(origin="Amber Fort",destination="Garden Inn",duration_minutes=30)]
                rows["search_hotels"][0].update(check_in_date="2027-03-01",check_out_date="2027-03-04")
            rows["search_hotels"][0].update(price_per_night=2200, room_scope="all_rooms",
                                             currency="INR", price_source="retrieved")
        if "failure" in user_goal:
            rows = {"search_hotels": None}
        if "expire" in user_goal:
            service = main.app.state.service
            threading.Timer(1, lambda: setattr(service, "clock", lambda: time.time()+service.ttl+1)).start()
        tasks = {k: Row(tool_name=k, result=v, status="completed", error=None,
                        arguments={"city": "Jaipur"} if k == "search_hotels" else {}, execution_time=0) for k, v in rows.items()}
        return dict(final_response=text, execution_plan=Row(tasks=tasks))


main._ensure_fli_running = lambda: None
remote_mcp_manager.initialize = AsyncMock()
remote_mcp_manager.close = AsyncMock()
def real_graph():
    from app.core import llm
    from app.schemas.tool_result import ToolResult
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda

    def planner(prompt, **kwargs):
        if isinstance(prompt, str):
            return AIMessage(content="{}")
        if "restore-context" in str(prompt):
            assert "original-note" in str(prompt) and "Special Notes: second" not in str(prompt)
        return AIMessage(content=json.dumps({"tasks":[dict(description="Find sights", tool_name="search_places",
                                                          arguments={"city":"Jaipur"})]}))

    llm.init_chat_model = lambda *a, **kw: RunnableLambda(planner)
    graph = main.CoordinatorAgent()

    def reply(prompt):
        updated = "restore-context" in prompt[-1].content
        return AIMessage(content=json.dumps({"advice":"timing" if updated else "flexibility"}))

    def provider(task, **kwargs):
        if task.tool_name in {"search_flights", "search_hotels"}:
            return ToolResult(success=True, data=[])
        assert task.tool_name == "search_places"
        time.sleep(0.7)
        return ToolResult(success=True, data=[dict(name="Amber Fort", city="Jaipur", rating=None)])

    graph.responder.client = RunnableLambda(reply)
    graph.executor_router.execute = provider
    return Orchestrator(graph)


main.app.state.service_factory = real_graph if "graph" in sys.argv else lambda: Orchestrator(Synthetic())
server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=18083, log_level="warning"))


def shutdown():
    sys.stdin.readline()
    server.should_exit = True


threading.Thread(target=shutdown, daemon=True).start()
server.run()
