# A05 — New Regression Results

Executed `uv run --no-sync pytest tests/regression/ -v` (14 items collected):
- **Passed:** `test_merge_plans_preserves_existing_tasks_on_empty_update`, `test_unauthorized_tool_blocked_before_invocation`, `test_empty_destination_rejected`, `test_tool_result_success_with_data`, `test_tool_result_valid_empty_search`, `test_raised_timeout_triggers_retry_state`, `test_deterministic_budget_sum_exact`.
- **Expected Failures (`xfail(strict=True)`):** `ISSUE-01` (shared memory), `ISSUE-02` (`ToolResult(success=False)`), `ISSUE-04` (5 adults -> 2 rooms), `ISSUE-08` (negative budget/days/pax), `ISSUE-09` (same-currency conversion).
- **Note:** `test_replanning_termination.py` failed on `route_after_scheduler` signature/state keys (to be aligned with `SchedulerResult` fields in Phase B).
