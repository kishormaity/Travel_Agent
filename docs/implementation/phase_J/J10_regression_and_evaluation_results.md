# J10 regression and evaluation results

## Offline acceptance runs

PostgreSQL 17.12 environment and frontend

| Suite | Passed |
| --- | ---: |
| Core and regression | 387 |
| API | 5 |
| Specialist | 61 |
| Persistence | 12 |
| LLM | 33 |
| Frontend | 18 |
| Total | 516 |

No failures or expected failures. Live OctoTrip excluded. Additional explicit contract capture passed once (517 including supplemental coverage). PostgreSQL 18.7 repeat passed 387 core, 5 API and 12 persistence. Do not count repeats, browser or profiling as extra standard tests. See evidence/wayfarer_J_*.txt. Starlette TestClient warning remains. Both disposable databases used local migrations. TypeScript, ESLint, production build and Chrome browser flow passed with loopback backend, PostgreSQL, SSE, ownership and two restarts. No hosted tests.

The 35 added regression cases include all 30 numbered scenarios in evals/datasets/wayfarer_j_v1.json. The pytest dispatch in tests/regression/test_phase_j.py uses deterministic assertions with synthetic evidence. This measures individual behaviors, not 30 live end-to-end trips.

### Historical comparison

Preserved original v1 dataset and result. The evaluation test writes a separate wayfarer_v1_phase_J.json. End-to-end success remains 31/34 including three unsuccessful abstentions. Schema and DAG each 38/38, recall 32/32, arguments 33/33, constraints 31/31, dependency 1/1, replan 34/34, budget and provenance each 10/10, uncertainty 7/7, isolation 1/1 and failure handling 6/6.

Removing unnecessary sightseeing from proxy, weather-span, oneway, unknown-fare, no-return, rooms and stay changes precision from 48/48 to 41/41, task completion from 46/48 to 39/41 and supported claims from 59/59 to 52/52. Two incomplete tasks remain. No live Groq or travel API requests were authorized for this phase.

### Backend commands

Use only an isolated test database with the repository test guard.

~~~text
uv run --no-sync pytest tests/persistence/ -q --tb=short
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
uv run --no-sync pytest tests/test_api_endpoints.py -q
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
uv run --no-sync pytest tests/llm/ -q --tb=short
uv run --no-sync pytest tests/regression/test_phase_j.py -q
uv run --no-sync pytest tests/regression/contract_phase_j.py -q
~~~
