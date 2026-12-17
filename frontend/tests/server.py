"""Loopback-only synthetic coordinator launched by tests/browser.mjs."""
import os
import time
from types import SimpleNamespace as Row
from unittest.mock import AsyncMock

for key in list(os.environ):
    if key.startswith("WAYFARER_") or key.endswith(("_API_KEY", "_TOKEN")):
        del os.environ[key]
os.environ.update(PYTHON_DOTENV_DISABLED="1", WAYFARER_ENV="development",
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
            rows["search_hotels"][0].update(price_per_night=2200, room_scope="all_rooms",
                                             currency="INR", price_source="retrieved")
        if "failure" in user_goal:
            rows = {"search_hotels": None}
        if "expire" in user_goal:
            service = main.app.state.service
            service.clock = lambda: time.time() + service.ttl + 1
        tasks = {k: Row(tool_name=k, result=v, status="completed", error=None,
                        arguments={"city": "Jaipur"} if k == "search_hotels" else {}, execution_time=0) for k, v in rows.items()}
        return dict(final_response=text, execution_plan=Row(tasks=tasks))


main._ensure_fli_running = lambda: None
remote_mcp_manager.initialize = AsyncMock()
remote_mcp_manager.close = AsyncMock()
main.app.state.service_factory = lambda: Orchestrator(Synthetic())
uvicorn.run(main.app, host="127.0.0.1", port=18083, log_level="warning")
