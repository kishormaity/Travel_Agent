import json
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage

from app.agents.coordinator_agent import CoordinatorAgent
from app.schemas.planner.task import TaskStatus
from app.schemas.tool_result import ToolResult
from app.agents.coordinator_agent import route_after_scheduler
from app.agents.graph_state import SchedulerResult
from app.schemas.planner.execution_plan import ExecutionPlan


def test_replanning_terminates_at_max_attempts(make_task):
    state = {
        "execution_plan": ExecutionPlan(tasks={1: make_task(1)}),
        "scheduler_result": SchedulerResult(has_ready_tasks=False, failed_tasks=[1]),
        "replan_count": 3,
        "max_replan_attempts": 3,
    }
    assert route_after_scheduler(state) == "responder"


def test_replanning_continues_below_max_attempts(make_task):
    state = {
        "execution_plan": ExecutionPlan(tasks={1: make_task(1)}),
        "scheduler_result": SchedulerResult(has_ready_tasks=False, failed_tasks=[1]),
        "replan_count": 1,
        "max_replan_attempts": 3,
    }
    assert route_after_scheduler(state) == "planner"


@pytest.mark.parametrize("steps,budget", [
    ("S", 3), ("IS", 3), ("VS", 3), ("IIII", 3), ("FFFF", 3),
    ("FIFS", 3), ("FS", 3), ("FF", 1), ("F", 0), ("I", 0),
])
def test_graph_attempts(steps, budget, monkeypatch):
    """I = bad JSON, V = invalid tool, F/S = runtime failure/success."""
    agent = CoordinatorAgent()
    counters = []
    calls = []
    trace = []
    stream = agent.graph.stream

    def observe(inputs, config):
        assert inputs["max_replan_attempts"] == budget
        for kind, event in stream(inputs, config, stream_mode=["updates", "values"]):
            if kind == "values":
                state = event
            elif "planner" in event:
                counters.append(event["planner"]["replan_count"])
                print(steps, "planner counters", counters)
                assert counters == list(range(len(counters)))
                assert len(counters) <= len(steps)
            if kind == "updates":
                for node, update in event.items():
                    if isinstance(update, dict) and "execution_plan" in update:
                        plan = update["execution_plan"]
                        trace.append((node, getattr(plan, "value", plan).request_id))
        return state

    monkeypatch.setattr(agent.graph, "invoke", observe)

    def reply(prompt):
        if isinstance(prompt, str):
            return AIMessage(content="{}")
        step = steps[min(len(counters), len(steps) - 1)]
        task = {"tool_name": "unknown" if step == "V" else "convert_currency",
                "description": "Convert", "arguments": {
                    "from_currency": "USD", "to_currency": "INR", "amount": 1}}
        return AIMessage(content="bad json" if step == "I" else json.dumps({"tasks": [task]}))

    def execute(task, **kwargs):
        step = steps[len(counters) - 1]
        calls.append(step)
        if step == "F":
            return ToolResult(success=False, error="unavailable")
        return ToolResult(success=True, data={"converted_amount": 85})

    agent.llm_client = Mock()
    agent.llm_client.invoke.side_effect = reply
    agent.executor_router.execute = execute
    agent.responder.generate_response = Mock(return_value="done")
    result = agent.run_full("Convert USD", max_replan_attempts=budget)["state"]
    if steps == "IIII":  # A second identical malformed output terminates repair.
        steps = "II"
    assert counters == list(range(len(steps)))
    assert calls == [s for s in steps if s in "FS"]
    assert result["replan_count"] == len(steps) - 1
    assert result["final_response"] == "done"
    assert result["validation_result"].valid == (steps[-1] != "I")
    plan = result["execution_plan"]
    assert [t.status for t in plan.tasks.values()] == [
        TaskStatus.FAILED if s == "F" else TaskStatus.COMPLETED for s in calls
    ]
    assert plan.request_id and all(rid == plan.request_id for _, rid in trace), trace
