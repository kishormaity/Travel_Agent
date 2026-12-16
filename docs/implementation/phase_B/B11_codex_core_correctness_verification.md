# B11 — Core correctness verification

**Phase B offline checks PASS. Overall verification PARTIAL.** The separate API suite still has one unseeded-trip failure. Branch `feature/wayfarer-v2-reliability`, HEAD and baseline `774ce693caee94ca599356b606b1d48ef281450a`. The original five production edits, earlier reports, regression harness and earlier ZIP were retained. No commit or push.

## Graph evidence

The initial edge goes from load_memory to planner. Both recoverable validator errors and best-effort scheduler failures check the same limit, then pass through prepare_replan once. Fail-fast and exhausted requests go to the responder. Prompt construction previously inferred recovery from tasks and only raised a runtime counter of zero. It now reads the counter. The rejected proposal's pending work is removed before another attempt. The scheduler keeps failure history while considering only newly proposed failures for recovery.

The test streamed updates and values from the compiled coordinator with fake model and executor responses. Assertions bound excess attempts directly. No recursion error was used. I means invalid JSON, V unknown tool, F runtime failure and S successful execution.

| Sequence | Limit | Observed planner counts after fix |
| --- | ---: | --- |
| S | 3 | 0 |
| IS, VS, FS | 3 | 0 → 1 |
| IIII, FFFF, FIFS | 3 | 0 → 1 → 2 → 3 |
| FF | 1 | 0 → 1 |
| F, I | 0 | 0 |

Before correction FFFF stopped at the assertion `[0, 1, 1] != [0, 1, 2]`. FIFS reached 0, 1, 2, 2. FS went back to the planner despite success and VS retried an already rejected task. See graph, red, after and final logs.

## Reuse and isolation

The old passenger test had no result. A ToolResult containing a NormalizedFlightOffer now reaches the comparison spy. Identical arguments retain completed ID 1 and its offer. Changing only adults creates pending ID 2. All 30 individual input variations include a positive control and run the direct comparator and reconciliation. The six registry schemas cover flight endpoints, dates, passengers, both class fields, currency and stops, hotel city, dates, adults, rooms and limit, weather city, dates and days, conversion amount and pair, route endpoints and mode, and places city, category and limit. Return date selects round trip. Hotel country and currency are not separate registry fields.

Strict schema validation fills defaults. Unknown fields participate in the comparison. Invalid input, reasoning tasks and dependent tasks skip reuse conservatively. Rejected envelopes, missing results and malformed payload shapes cannot be reused. Empty search lists are successful and reusable. Legacy raw search rows and mapping results remain supported. Shape checks do not validate the factual content of each provider record. Two-pass remapping follows the replanner's global start ID and retains edges after reuse.

Arbitrary foreign UUIDs used to replace the plan. The coordinator now explicitly overwrites the execution channel on entry. All planner, scheduler and worker plan updates carry the request ID. Foreign patches are ignored, including empty patches. Compatible ID-less partial updates remain supported. Explicitly set fields preserve lineage and nested ToolResult types that model_dump previously flattened. The Jaipur → Goa test retains conversation history with fresh tasks. A parallel places/weather run kept a successful empty result, retried only failed work via replanning, retained IDs 1–3 and version 2, then ran both tools anew with IDs 1–2 and count zero on the same thread.

LangGraph joins worker writes within an invocation. Sequential calls do not leave worker updates queued across turns. A UUID cannot order concurrent checkpoint writes. Simultaneous invocations sharing a thread, untagged hostile updates and session memory ownership remain outside this guarantee. Same-session serialization is a Phase C dependency.

## Retry and offline boundaries

Explicit false or a permanent HTTP status wins conflicts. True alone, 429 and 5xx permit retries. Missing signals and malformed flags fail closed. Three allowed attempts produced three provider calls on exhaustion and one for permanent errors. A timeout followed by success with three throwing progress callbacks took two calls. The executor retains error text and retry counts. Provider metadata is optional. Weather preserves exception classification, flight failures no longer masquerade as empty results, and a failed round-trip leg fails the combined operation. Opaque MCP error strings without structured signals remain nonretryable. HTTP errors with message bodies had lost status information. Routing and places could turn provider failures into successful misses. Typed HTTP causes and validation failures now reach the policy.

The shared fixture covers the named core/API modules and regression tests. Explicit offline runs disable dotenv, provider keys and tracing in the test process. Guards cover HTTPX default sync/async transports, Requests session send, curl-cffi sync/async requests, Python connect/connect_ex and getaddrinfo. Windows asyncio's internal loopback socketpair is allowed. The model factory returns a local runnable that records unexpected invocation. MCP startup and tools cache are isolated, client construction and sync execution blocked, and the real async authorization check runs against a fake cache. Both Fli startup helpers are stubbed for the affected paths. API TestClient uses in-process ASGI with mocked lifespan dependencies. Unconsumed attempts fail teardown and force a nonzero session exit even under xfail. The PUT negative control uses a fake connection pool. No live requests were observed. This is fixture-level coverage, not an OS firewall. Arbitrary collection imports, native code, subprocesses and unrelated integration suites are outside its scope.

## Commands and results

All pytest commands used `uv run --no-sync pytest` with UV_OFFLINE=1 and PYTHON_DOTENV_DISABLED=1. ZIP evidence filenames below omit the .txt extension.

| Log | Remaining arguments | Result | Exit |
| --- | --- | --- | ---: |
| guard | tests/regression/test_offline.py -q | 1 failed, fake pool reached | 1 |
| graph | tests/regression/test_offline.py tests/regression/test_replanning_termination.py tests/regression/test_execution_plan_isolation.py -q --tb=short | 12 failed, 7 passed | 1 |
| before | tests/regression/ -q --tb=short -rxX | 66 failed, 27 passed, 4 xfailed, 1 warning and 1 teardown error from blocking asyncio socketpair | 1 |
| red | tests/regression/ -q --tb=short -rxX | corrected harness, 66 failed, 28 passed, 4 xfailed | 1 |
| after | tests/regression/ -q --tb=short -rxX | 94 passed, 4 xfailed | 0 |
| providers_red / providers_green | tests/regression/ -k 'http_failure_through_registry or parallel_replan' -q --tb=short | 5 failed and 1 passed → 6 passed, 98 deselected each | 1 / 0 |
| xfails | tests/regression/test_request_validation.py tests/regression/test_session_isolation.py tests/regression/test_travel_data_correctness.py -q --runxfail --tb=short | 4 intentional failures, 2 passed | 1 |
| final | tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX | 137 passed, 4 xfailed in 3.99s | 0 |
| api_collection / api | tests/test_api_endpoints.py -q | import-time client lacked credentials → guarded import, 2 passed, 1 failed, 1 Starlette deprecation warning in 1.05s | 2 / 1 |

The four strict xfails reproduced shared memory markers, missing numeric validation, two rooms for five adults and one mocked INR-to-INR GET after a valid synthetic conversion. API test_get_trip_default expects 200 for trip-demo in an empty TRIP_STORE and got 404. The fixture assertion remains intact.

## Complete change inventory

Production diff against HEAD includes 15 files (+148/−195). Tracked total including shared and API fixtures is 17 files (+235/−199). Git diff excludes untracked regression and documentation files. `git diff --check` exited 0.

- app/agents/coordinator_agent.py
- app/agents/execution_subgraph.py
- app/agents/flight/agent.py
- app/agents/graph_nodes.py
- app/agents/graph_state.py
- app/agents/planner_subgraph.py
- app/agents/retry_policy.py
- app/schemas/planner/execution_plan.py
- app/schemas/tool_result.py
- app/services/currency_service.py
- app/services/geocoding_service.py
- app/services/maps_service.py
- app/services/places_service.py
- app/tools/flights.py
- app/tools/weather.py

Test and review changes follow. Other regression files are included unchanged.

- tests/conftest.py and tests/regression/conftest.py share the offline guard.
- tests/test_api_endpoints.py defers app import and exercises mocked startup.
- tests/regression/test_offline.py adds test_unexpected_transport_blocked.
- tests/regression/test_replanning_termination.py adds test_graph_attempts.
- tests/regression/test_execution_plan_isolation.py corrects test_new_request_id_resets_execution_plan and test_same_thread_two_requests_isolated_execution_plans and adds test_foreign_worker_ignored, test_partial_updates_keep_lineage_and_envelope and test_parallel_replan_reuses_only_this_turn.
- tests/regression/test_task_equivalence.py corrects test_identical_flight_task_reused_during_replan and test_changed_passenger_count_prevents_reuse and adds test_each_input_affects_reuse, test_unusable_result, test_dependencies_prevent_unsafe_reuse, test_defaults_and_unknowns and test_replan_dependency_after_reuse.
- tests/regression/test_tool_result_semantics.py adds test_retry_budget, test_malformed_output, test_retry_then_success_with_broken_callback, test_flight_failure_is_not_empty, test_weather_timeout_preserves_retry_signal and test_http_failure_through_registry.
- tests/regression/test_travel_data_correctness.py corrects test_same_currency_conversion_short_circuits.
- docs/implementation/IMPLEMENTATION_CONTEXT.md
- docs/implementation/phase_B/B11_codex_core_correctness_verification.md
- wayfarer_phase_B_codex_review.zip contains the diff, sources, tests, reports and raw evidence.
