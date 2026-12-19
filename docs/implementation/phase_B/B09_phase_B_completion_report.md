# B09 — Phase B Completion Report

- **Branch:** `feature/wayfarer-v2-reliability`
- **Production Files Modified:**
  1. `app/agents/execution_subgraph.py`: `run_executor_node` now raises `RuntimeError` when `isinstance(output, ToolResult) and not output.success`, preventing failed tools from being marked `TaskStatus.COMPLETED`.
  2. `app/agents/planner_subgraph.py`: Removed `[PlannerLatencyOptimization]` dependency-stripping block, preserving explicit planner dependencies and fixing all 4 `tests/test_state_reconciliation.py` failures.
- **Test Files Updated:**
  - `tests/regression/test_tool_result_semantics.py`: Removed `@pytest.mark.xfail` on `test_tool_result_failure_not_marked_completed`; now asserts `TaskStatus.FAILED` and `error == "Provider timeout"`.
  - `tests/regression/test_session_isolation.py`: Updated to test two distinct `thread_id`s (`thread_a`, `thread_b`) as `xfail(strict=True)` for Phase C (`ISSUE-01`).
