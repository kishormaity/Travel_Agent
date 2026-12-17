# Phase G engineering and evaluation

17 December 2026 | feature/wayfarer-v2-reliability | Pending independent review

Phase F was matched against the accepted bundle, then committed locally with approval as 31bd8f25c512a24ab1a70538d27c80736b219597 (25 files). Phase G is the working tree delta against that commit. No dependency or lockfile changes. No push. PostgreSQL 17.12 verification used a separate approved disposable loopback cluster and per-test schemas on wayfarer_test at migration f001.

## Model boundary

The working environment selects Groq openai/gpt-oss-120b, then openai/gpt-oss-20b and qwen/qwen3.8-27b. With dotenv disabled the source defaults place Qwen first. Availability of both fallback models in this account is untested. All active calls go through app/core/llm.py. The coordinator shares one request trace with nested graph nodes. The following limits apply to every attempt. The original implementation used general chat invocation, JSON in the planner prompt, permissive extraction defaults and unconstrained response prose.

| Caller | Input | Output and failure | Output tokens |
|---|---|---|---:|
| planner_subgraph initial and replan | Trusted tool descriptions, schema and clock. Human JSON holds current request, fields, history, inference and prior task IDs, names, states and edges | Strict PlannerResponse, registry and graph checks. Invalid proposals spend the shared three-replan allowance. Provider exceptions propagate |4096|
| graph_nodes.infer | Human text containing schemas and quoted, bounded conversation | Known keys, strict types, actual currencies, positive finite budgets, bounded lists, cabin and time checks. Failure yields missing values and a failed flag |768|
| ConversationMemory | Separate instructions and human transcript at 300 words or 1500 characters | Nonempty summary up to 6000 characters. Failed or oversized compression leaves boundary unchanged |1500|
| execution_subgraph via ExecutorRouter and LLMExecutor | Static instructions plus JSON description, request and arguments | Nonempty reasoning text capped at 4000 characters, excluded from factual display. Failure follows task policy |1024|
| ResponseAgent | Static choice contract and current request with deterministic observations | Only a recognized recommendation key selects an application sentence. Invalid output yields a fixed caution. No result yields a clarification |512|

Result formatting, legacy compact summary helper, scheduling and trip extraction make no additional model calls. No tool permission is inferred from text. The existing canonical MCP authorization, read-only tools, owner checks, request IDs, admission limits and scheduler remain in force. Fli launch paths now use a runtime allowlist and disable dotenv. Backend secrets and database URLs are excluded. Specialist telemetry omits result bodies. External error strings elsewhere in legacy adapters still warrant operational log review.

### Structured output and bounded attempts

Inspected LangChain 1.3.11, langchain-core 1.4.8, langchain-groq 1.1.3 and groq 0.37.1. ChatGroq.with_structured_output exposes function_calling, json_schema and json_mode with optional strict and include_raw. [Groq structured outputs](https://console.groq.com/docs/structured-outputs) describes strict schemas for the GPT OSS models. Strict objects require closed properties and required fields. PlannerTask accepts a dynamic argument object with different defaults per tool. A provider-specific closed union would duplicate registry contracts. Function calling would require a second representation of proposed tasks and dependency edges. [LangChain Groq integration](https://docs.langchain.com/oss/python/integrations/chat/groq) and the installed interface support forwarding response_format. Use JSON object mode on the two recognized Groq GPT OSS IDs and explicit prompt_json elsewhere, with the same local checks. JSON mode only ensures JSON syntax. No capability downgrade after an invalid request. [Model catalog](https://console.groq.com/docs/models) lists 131072 context for the GPT OSS pair. Qwen capabilities and context remain unverified.

Strict extra-field rejection, required task array, maximum 16 proposals per generation and 32 tasks overall. Dependencies must be distinct integer references to actual historical IDs or proposed IDs. Cycle and self-reference detection run at the graph gate. Registered schema validation rejects extras including kwargs, invalid ranges, unsupported routes and invalid dates. Facts are applied before reuse and dispatch. Invalid plans never authorize tools. The inherited form destination enrichment can add sightseeing to an empty proposal. Raw empty travel proposals receive no success credit in evaluation.

SDK retries are disabled. Each logical call tries at most three distinct configured models in order. Only timeout, connection, HTTP 408, 429 and 5xx permit moving on. Validation and authentication errors stop. Replanning and task retries are separate execution budgets. Request traces retain up to 256 attempt records with ID, purpose, provider, reported model when supplied or requested ID otherwise, attempt number, fallback, latency, strategy, estimate, output limit and outcome. Counts derive from the retained rows. Truncation is flagged. An attempt is a client invocation, not independent proof of a network delivery. Missing token counts stay null. usage_metadata takes precedence over response_metadata.token_usage. No prompts or raw completions enter traces. The run_full trace is internal, not a persistent API log.

### Context, requirements and facts

Reserve the output cap against 48000 approximate units. Count UTF-8 bytes plus 64 framing units and 32 per message, including trusted instructions and all serialized fields. This conservative sizing heuristic is independent of provider billing. Reduce history from the oldest end then discard optional inference before rejecting an oversized planner prompt. Keep the current request and validated fields. Above 30000 transcript bytes use the recent tail without advancing the summary boundary. Keep 24 messages and adjust the boundary when trimming. Unstructured details can age out after failed summarization.

Store original_request and validated_request on the owned revision snapshot, excluding free-text notes from the typed fields. Earlier snapshots remain untouched. New saved revisions update the displayed envelope and deterministic extraction together. Reload the latest saved facts on restart. No schema migration. Recognized English changes include explicit destination, ISO dates, duration, counts, cabin, trip type, currency and budget. Currency changes clear unconverted budgets. Conflicts preserve prior values and disable saving. Explicit independent requests omit prior context for that turn. Unsaved suggestions do not mutate the saved facts. Older Phase F snapshots without validated fields require a fresh form for typed revisions. Arbitrary prose, unstated intentions and changes across unsaved turns are not reliably understood.

Single-city stays use the validated window, with the departure plus duration defining accommodation coverage even for one-way flights. No generated flight date substitutes for an undated form. Multi-city stays require bounded windows and the existing disjoint coverage checks. The first city is the primary flight arrival. Complex multi-leg intent requires clarification. The existing budget calculator alone supplies numerical totals. Unknown costs, missing coverage and partial results retain uncertainty. Counts, conversion, weather provenance and first quote scope use tool data. No generated prices, ratings, flight identifiers or booking promises enter the narrative. Hotel descriptions and attraction metadata do not enter the recommendation model. Provider records and estimated itinerary remain available separately. This narrower response style trades open-ended writing for deterministic claims. There is no universal fact checker.

## Deterministic results

Run uv run --no-sync pytest tests/llm/test_evaluation.py -q under the offline guard. evals/datasets/wayfarer_v1.json uses a fixed 2026-12-17 planner clock and synthetic dates. Each case defines a scripted planner proposal, context, required, optional and forbidden tools, positional field checks, dependencies, provider outcome selectors, status, factual evidence, optional price tuples and uncertainty. evals/run.py injects fixtures at ToolExecutor.execute, leaving graph scheduling, validators, retry classification, reconciliation, final response and trip extraction active. Transient backoff delays are zeroed. The 34 cases include negative controls and intentionally rejected tools. Names are checked against AVAILABLE_TOOLS. These are integration measurements with scripted proposals. They cannot establish live reasoning accuracy. Results and per-case evidence are in evals/results/wayfarer_v1.json. Missing provider usage is null. A mutation test changes both a claim and a city.

| Metric | Passed / eligible | Unit and criterion |
|---|---:|---|
| Planner schema |38/38|Scripted proposals including replans accepted by strict structural schema |
| DAG |38/38|Drafts with existing references and acyclic ordering. Fixtures use local numbering |
| Required-tool recall |32/32|Required case/tool pairs actually dispatched |
| Tool precision |48/48|Final graph tasks on case allowlist, including optional sights |
| Arguments |33/33|Expected positional tasks passing schema and all specified field comparisons |
| Constraints |31/31|Cases with expected arguments or reset satisfying them and specified saved fields |
| Dependency correctness |1/1|Explicit edge-set fixtures matching exactly |
| Task completion |46/48|Completed tasks among retained graph tasks including injected failures |
| Failure handling |6/6|Failure, retry, rejected argument or empty cases matching status and specified recovery behavior |
| Replan budget |34/34|Runs within three replans and exactly one initial draft plus a draft per replan |
| Numerical budget |10/10|Expected category amounts including unavailable null. No independent total calculator |
| Price provenance |10/10|Expected category provenance labels |
| Supported claims |59/59|Displayed factual lines matching the fixture allowlist, excluding fixed advice and clarification. Zero unsupported lines |
| Uncertainty |7/7|Explicit qualification or clarification observed with no dispatch on abstention |
| Isolation |1/1|Other thread marker absent in current planner prompts. Separate PostgreSQL ownership tests cover restart |
| End-to-end |31/34|Nonempty dispatch, expected outcome, protected roles, no forbidden dispatch and all applicable checks except raw completion. Expected failure handling counts. Three correct abstentions receive no travel success credit |

The rejected transport and payment fixtures end in clarification with estimated status because no provider ran. Negative cases assert no dispatch. Explicit dependency and session metrics have very small denominators. An optional reviewer could score clarity, usefulness and actionable next steps from 0 absent, 1 partial, 2 clear per dimension. No judge was invoked. The narrow recommendation vocabulary limits the value of a second model, whose style preferences and sampling variability could bias ratings.

## Separately authorized live check

Exactly three synthetic planner-only Groq calls to openai/gpt-oss-120b, one each for conversion, attractions and one-way business flights. No retries, fallback, replan, judge, travel provider or private history. The script caps estimated input at 12000 and output at 4096 per request. All three JSON object proposals passed local checks and matched the specified tool arguments. See evals/live.py and evals/results/live.json. Any rerun needs new authorization.

| Case | Estimated input | Reported input | Reported output | Total |
|---|---:|---:|---:|---:|
| Conversion |8927|2127|194|2321|
| Attractions |8931|2125|147|2272|
| Flight |8987|2147|470|2617|
| Total |26845|6399|811|7210|

No billing claim or improvement over an earlier model baseline. This smoke test preceded subsequent context and graph guard refinements. Neither fallback received live traffic.

## Regression evidence

All final commands exited 0. Synthetic offline tests use PYTHON_DOTENV_DISABLED=1 and UV_OFFLINE=1. The database fixture requires the approved isolated loopback WAYFARER_TEST_DATABASE_URL. No live travel calls. Core 312, API 5, specialist 61 (one live case deselected), PostgreSQL 12, LLM 33 including one dataset harness, frontend 18. Total 441 with zero xfails. FastAPI TestClient emitted a Starlette deprecation warning. Browser checks used the loopback production build and a synthetic graph provider across two backend restarts. Chrome exercises both an undated partial budget and a dated three-night stay with a complete cost estimate. A normal production build also passed.

```text
uv run --no-sync pytest tests/persistence/ -q --tb=short
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
uv run --no-sync pytest tests/test_api_endpoints.py -q
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
uv run --no-sync pytest tests/llm/ -q --tb=short
cd frontend
node --test tests/contracts.mjs
pnpm exec tsc --noEmit
pnpm lint
NEXT_PUBLIC_API_URL=http://127.0.0.1:18083 pnpm build
node tests/browser.mjs
pnpm build
```

Earlier red tests and final raw logs are separated by filename in the bundle. Initial checks reproduced secret inheritance, privileged history, malformed dependencies, inference defaults, unsupported booking prose, short stays, oversized context, independent history, missing dates and lost seasonal provenance.

### H0 acceptance correction

The reviewed G archive matched the workspace. Seven failing offline checks reproduced loss of country and region, including KCZ becoming COK. Qualified destinations now survive constraint enforcement, attraction enrichment, geocoding, hotel records and budget grouping. Known qualified airports are checked against country metadata. Unknown or conflicting regions require clarification. Cambridge in Massachusetts has no implicit flight substitution. Separate qualified destinations with semicolons for clarity. The resolver is deliberately local and incomplete. Airport identity does not prove scheduled service. The targeted geography and LLM checks passed with the 34-case dataset unchanged.

### Deferred work

Phase H remains unstarted. Admission can evict a saved trip before replacement succeeds. Expired anonymous sessions can remove trips. Refresh loses the bearer. Interrupted graphs cannot resume. End-to-end deadline propagation, retention and deployment hardening remain open. No new infrastructure, embeddings, booking, payments or production database access.
