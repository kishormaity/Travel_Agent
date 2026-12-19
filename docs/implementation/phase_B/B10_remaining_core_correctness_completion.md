# B10 — Remaining Core Correctness Completion

**Branch:** `feature/wayfarer-v2-reliability`

---

## 1. Production Changes
- `app/agents/execution_subgraph.py:92-99`: `ToolResult(success=False)` inspects `metadata.get("retryable")` and `metadata.get("status_code") in {429, 500, 502, 503, 504}` to raise `TimeoutError` (retryable) or `ValueError` (permanent).
- `app/schemas/planner/execution_plan.py:22`: Added `request_id: str | None = None`.
- `app/agents/graph_state.py:151-152`: `merge_plans` resets `ExecutionPlan` when `new_updates.request_id` differs from `existing.request_id`.
- `app/agents/coordinator_agent.py:175`: `run_full()` assigns `request_id=str(uuid4())` to each fresh `ExecutionPlan`.

## 2. New Regression Tests
- `tests/regression/test_task_equivalence.py` (2 tests)
- `tests/regression/test_dependency_correctness.py` (2 tests)
- `tests/regression/test_execution_plan_isolation.py` (`test_new_request_id_resets_execution_plan`)
