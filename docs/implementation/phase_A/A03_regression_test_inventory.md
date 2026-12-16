# A03 — Regression Test Inventory

Created under `tests/regression/`:
1. `conftest.py`: `block_external_network` (`autouse=True`) + `make_task` fixture.
2. `test_tool_result_semantics.py`: `ToolResult` success, empty, `success=False` (`xfail`), and `TimeoutError` retry.
3. `test_replanning_termination.py`: `route_after_scheduler` replanning bounds.
4. `test_execution_plan_isolation.py`: `merge_plans` preservation on empty update.
5. `test_session_isolation.py`: `CoordinatorAgent.self.memory` isolation (`xfail`).
6. `test_request_validation.py`: `CreateTripRequest` empty destination & negative bounds (`xfail`).
7. `test_mcp_authorization.py`: `RemoteMCPClientManager` unauthorized tool block.
8. `test_travel_data_correctness.py`: Budget sum, 5-adult room allocation (`xfail`), same-currency conversion (`xfail`).
