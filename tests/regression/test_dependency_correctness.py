from app.agents.graph_nodes import scheduler_node
from app.schemas.planner.execution_plan import ExecutionPlan
from app.schemas.planner.task import TaskStatus


def test_independent_tasks_dispatched_together(make_task):
    plan = ExecutionPlan(tasks={1: make_task(1, "search_flights"), 2: make_task(2, "search_hotels")})
    res = scheduler_node({"execution_plan": plan}, {})
    assert set(res["scheduler_result"].ready_tasks) == {1, 2}


def test_failed_prerequisite_blocks_dependent_task(make_task):
    t1 = make_task(1, "search_flights", status=TaskStatus.FAILED)
    t2 = make_task(2, "search_hotels", depends_on=[1], status=TaskStatus.PENDING)
    plan = ExecutionPlan(tasks={1: t1, 2: t2})
    res = scheduler_node({"execution_plan": plan}, {})
    assert 2 not in res["scheduler_result"].ready_tasks
    assert 2 in res["scheduler_result"].failed_tasks
