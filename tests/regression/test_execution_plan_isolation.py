from app.schemas.tool_result import ToolResult
from unittest.mock import MagicMock
from app.agents.coordinator_agent import CoordinatorAgent
from app.agents.graph_state import merge_plans
from app.schemas.planner.execution_plan import ExecutionPlan
from app.schemas.planner.task import TaskStatus


def test_merge_plans_preserves_existing_tasks_on_empty_update(make_task):
    t1 = make_task(1, status=TaskStatus.COMPLETED)
    existing = ExecutionPlan(tasks={1: t1}, request_id="req-1")
    empty_update = ExecutionPlan(tasks={})
    merged = merge_plans(existing, empty_update)
    assert merged.request_id == "req-1"
    assert 1 in merged.tasks
    assert merged.tasks[1].status == TaskStatus.COMPLETED


def test_identical_request_ids_preserve_and_merge_tasks(make_task):
    t1 = make_task(1, status=TaskStatus.COMPLETED)
    t2 = make_task(2, status=TaskStatus.COMPLETED)
    p1 = ExecutionPlan(tasks={1: t1}, request_id="req-1")
    p2 = ExecutionPlan(tasks={2: t2}, request_id="req-1")
    merged = merge_plans(p1, p2)
    assert set(merged.tasks.keys()) == {1, 2}


def test_new_request_id_resets_execution_plan(make_task):
    t1 = make_task(1, status=TaskStatus.COMPLETED)
    existing = ExecutionPlan(tasks={1: t1}, request_id="req-1")
    fresh = ExecutionPlan(tasks={}, request_id="req-2")
    from langgraph.channels import BinaryOperatorAggregate
    from langgraph.types import Overwrite
    channel = BinaryOperatorAggregate(ExecutionPlan, merge_plans).from_checkpoint(existing)
    channel.update([Overwrite(fresh)])
    merged = channel.get()
    assert merged.request_id == "req-2"
    assert len(merged.tasks) == 0


def test_same_thread_two_requests_isolated_execution_plans():
    coord = CoordinatorAgent()
    # Mock LLM and ExecutorRouter so no external calls occur
    fake_llm = MagicMock()
    def _llm_reply(prompt, *args, **kwargs):
        text = str(prompt)
        if "extract" in text.lower() and "preferences" in text.lower() and "tool_name" not in text:
            city = "Goa" if "Plan Goa" in text else "Jaipur"
            return MagicMock(content=f'{{"destination": "{city}", "preferences": {{}}, "constraints": {{}}}}')
        if "Plan Goa" in text and "tool_name" in text:
            return MagicMock(content='{"tasks": [{"description": "Weather in Goa", "tool_name": "get_current_weather", "arguments": {"city": "Goa"}, "depends_on": [], "priority": 1}]}')
        if "Plan Jaipur" in text and "tool_name" in text:
            return MagicMock(content='{"tasks": [{"description": "Weather in Jaipur", "tool_name": "get_current_weather", "arguments": {"city": "Jaipur"}, "depends_on": [], "priority": 1}]}')
        return MagicMock(content="Synthesized itinerary.")
    fake_llm.invoke.side_effect = _llm_reply
    coord.llm_client = fake_llm
    coord.responder.client = fake_llm
    coord.executor_router.execute = MagicMock(side_effect=lambda task, **kw: ToolResult(
        success=True, data=[] if task.tool_name == "search_places" else {"temp": 28}))

    res1 = coord.run_full("Plan Jaipur", thread_id="shared-thread-1")
    res2 = coord.run_full("Plan Goa", thread_id="shared-thread-1")

    plan1 = res1["execution_plan"]
    plan2 = res2["execution_plan"]
    assert plan1.request_id != plan2.request_id
    assert len(plan2.tasks) >= 1
    assert all(t.arguments.get("city") == "Goa" for t in plan2.tasks.values())
    assert not any(t.arguments.get("city") == "Jaipur" for t in plan2.tasks.values())

    assert plan1.tasks and all(t.status == TaskStatus.COMPLETED for t in plan1.tasks.values())
    assert {t.tool_name for t in plan2.tasks.values()} == {"get_current_weather", "search_places"}
    assert all(t.status == TaskStatus.COMPLETED for t in plan2.tasks.values())
    assert "Plan Jaipur" in res2["planner_context"].conversation_summary
    assert res2["state"]["replan_count"] == 0


def test_foreign_worker_ignored(make_task):
    active = ExecutionPlan(request_id="current", tasks={1: make_task(1)})
    stale = ExecutionPlan(request_id="previous", tasks={2: make_task(2)})
    assert merge_plans(active, ExecutionPlan(request_id="previous")) == active
    assert merge_plans(active, stale) == active


def test_partial_updates_keep_lineage_and_envelope(make_task):
    active = ExecutionPlan(request_id="current", version=3, tasks={1: make_task(1)})
    done = make_task(1, status=TaskStatus.COMPLETED)
    done.result = ToolResult(success=True, data={"temp": 28})
    merged = merge_plans(active, ExecutionPlan(tasks={1: done, 2: make_task(2)}))
    assert merged.tasks[1].result == done.result
    assert merged.version == 3 and merged.request_id == "current"
    assert set(merged.tasks) == {1, 2}


def test_parallel_replan_reuses_only_this_turn():
    import json
    from collections import Counter
    from langchain_core.messages import AIMessage

    coord = CoordinatorAgent()
    coord.responder.generate_response = MagicMock(return_value="done")
    tasks = [
        dict(description="Places", tool_name="search_places", arguments={"city": "Goa"}),
        dict(description="Weather", tool_name="get_current_weather", arguments={"city": "Goa"}),
    ]
    coord.llm_client = MagicMock()
    coord.llm_client.invoke.side_effect = lambda prompt: AIMessage(
        content="{}" if isinstance(prompt, str) else json.dumps({"tasks": tasks}))
    calls = Counter()

    def execute(task, **kwargs):
        calls[task.tool_name] += 1
        if task.tool_name == "search_places":
            return ToolResult(success=True, data=[])
        if calls[task.tool_name] == 1:
            return ToolResult(success=False, error="unavailable")
        return ToolResult(success=True, data={"temperature_c": 28})

    coord.executor_router.execute = execute
    first = coord.run_full("Goa", thread_id="repeat")["state"]
    assert first["replan_count"] == 1
    assert calls == {"search_places": 1, "get_current_weather": 2}
    plan = first["execution_plan"]
    assert plan.version == 2 and plan.parent_version == 1
    assert plan.tasks[1].result == ToolResult(success=True, data=[])
    assert plan.tasks[2].status == TaskStatus.FAILED
    assert plan.tasks[3].status == TaskStatus.COMPLETED
    second = coord.run_full("Goa again", thread_id="repeat")["state"]
    assert second["replan_count"] == 0
    assert second["execution_plan"].request_id != plan.request_id
    assert set(second["execution_plan"].tasks) == {1, 2}
    assert calls == {"search_places": 2, "get_current_weather": 3}
