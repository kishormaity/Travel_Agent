# Phase H operational reliability and deployment

Engineering review against local checkpoint ed17d0fdadcd33625b0262a4c039c46f83fbefc5 on feature/wayfarer-v2-reliability. No Phase H commit, push, production database change, cloud service, billing change or deployment. The proposed release still needs separate approval and verification.

## Checkpoint and geography

Compared the accepted G ZIP SHA-256 777D9D0B1FC6BEE152B49C7921A665CC576B84ADB9494F282964667271F24306 and its source entries with disk. Seven red geography tests reproduced qualifier loss before correction. The 88-case targeted run passed, including the unchanged 34-scenario evaluation. With approval, the 39-file selective checkpoint included G, H0 and documentation.

Preserve city, state and country for form constraints, enrichment, hotel records, queries, extraction and stay grouping. Match airport metadata to country before dispatch. Kochi in Japan resolves to KCZ and Kochi in India to COK. Cambridge in Massachusetts does not inherit the UK airport. Unverified routes require clarification. Use semicolons between qualified cities. Ambiguous punctuation, unsupported aliases and informal prose remain limitations. Subsequent H14 evidence showed that a model can drop a country on the free-text path without any form. The retained raw proposal first failed replay. Explicit city-country text now qualifies matching city arguments and recognized follow-up changes. A weather fallback also checks the returned region and country. The original live evidence remains unchanged.

## Timing evidence

Run tests/regression/benchmark_operations.py explicitly under the offline pytest guard and disposable database fixture. The same script ran against the checkpoint and final code. Each timing has two warm-ups and 20 samples, in milliseconds. Columns give median / nearest-rank p95. Full raw samples are in evidence/wayfarer_H_before.txt, evidence/wayfarer_H_after.txt and evidence/wayfarer_H_final.txt. The intermediate result includes machine contention during other verification. The last run was separated from frontend builds after the workspace resumed. Host scheduling and Python timer resolution can shift all figures. Do not infer production speed or attribution from these small samples.

| Operation | Checkpoint | Intermediate | Final |
|---|---:|---:|---:|
| planner | 8.064 / 8.762 | 7.857 / 10.026 | 6.949 / 7.361 |
| validation | 4.072 / 4.707 | 5.56 / 16.832 | 0.019 / 0.024 |
| schedule | 0.034 / 0.063 | 0.025 / 0.041 | 0.015 / 0.029 |
| response | 5.42 / 5.713 | 6.415 / 10.076 | 5.387 / 5.764 |
| graph | 73.457 / 76.808 | 76.843 / 101.732 | 52.582 / 55.409 |
| two_requests | 109.567 / 114.729 | 112.532 / 149.687 | 66.363 / 71.286 |
| legs | 80.856 / 81.557 | 41.432 / 41.992 | 41.102 / 41.589 |
| rate | 57.299 / 70.178 | 56.761 / 67.462 | 29.579 / 31.389 |
| recover | 77.653 / 97.102 | 89.191 / 276.917 | 44.868 / 49.588 |
| currency | 51.861 / 56.502 | 87.46 / 493.722 | 29.325 / 30.353 |
| db | 1.503 / 1.837 | 1.489 / 2.435 | 0.73 / 0.852 |
| discovery | 48.668 / 58.264 | 24.59 / 31.847 | 16.587 / 18.336 |
| mcp | 14.436 / 17.544 | 15.775 / 16.658 | 16.752 / 18.242 |
| canonical_location | 0.304 / 0.529 | 0.005 / 0.01 | 0.002 / 0.005 |

Graph measures synchronous run_full wall time including two independent 20 ms fake providers, 5 ms planner and 5 ms response fixture. Two requests measures total concurrent pair time. This excludes network, browser and API admission. Validation and scheduling use the same two-task DAG. The planner includes prompt construction. The response fixture feeds invalid recommendation text to exercise safe fallback. The leg fixture delays each direction 40 ms. The barrier regression proves physical overlap independently of timer measurements. Discovery includes teardown and three concurrent fake endpoints delayed 10 ms each. MCP invocation includes schema checks and a 5 ms async fixture. Its median increased. The loop bridge and timeout handling have overhead. DB measures a pooled PostgreSQL 17 transaction with SELECT 1. Rate, recover and currency time complete evaluation cases including graph setup, zeroed retry delays and deterministic extraction. They are scenario times, not isolated production retry costs. Canonical location measures repeated Kochi, India lookups. Peak traced Python allocations for one warm graph were 295139, 305951 and 285705 bytes. These omit native allocations, subprocesses and total RSS.

## Execution and provider lifecycle

- WAYFARER_EXECUTION_SECONDS defaults to 90 and accepts 1–300. A monotonic absolute deadline starts at graph admission before storage reservation. Authentication and body handling precede this clock. Database pool waits, connection establishment and SQL have independent limits. An in-progress transaction may finish after the caller times out.
- A context variable propagates through coordinator, graph tasks, explicit leg context copies and MCP scheduling. Budget checks fence calls, retries, fallback attempts, replans and persistence. Model HTTP timeouts cap at 45 seconds. REST calls and Apify polling clamp finite timeouts to remaining time. HTTP phase timeouts are not an absolute cancellation facility. Synchronous REST clients close after use to avoid sharing session cookies across users. The external Fli child has an eight-second request timeout and independent retry behavior. A remote request already accepted by a provider can outlive caller cancellation.
- JSON responses use a shielded worker and HTTP 504. An expired SSE stream emits a timeout event and DONE. The worker alone releases the reservation. Completed data can survive a failed leg as partial before the deadline. At full expiration a late result is discarded before commit where possible. Running Python threads cannot be forcibly killed. The single process drains workers on shutdown before closing the database and provider loop. A noncooperative library may exceed graceful shutdown. Use the platform termination limit as the final bound.
- Flight searches allow four concurrent round-trip leg operations and at most two extra helper threads. Saturated pairs run in order under the same leg semaphore. Failed legs remain independent. Passenger, currency, direction, group price, scope and incomplete journey checks stay intact. Single-leg calls are separately bounded by graph execution and provider controls. The validator reads required Pydantic fields without regenerating every schema.
- Installed langchain-mcp-adapters 0.3.1 and MCP 1.30.0 expose streamable HTTP timeout, SSE read timeout and per-server get_tools. One owned thread and event loop host synchronous calls, with concurrent discovery, an async discovery lock and scoped adapter sessions. No cross-loop persistent session sharing. Discovery has eight seconds per provider and refreshes on demand after 30 seconds if degraded or 600 seconds if healthy. Sync waits cancel the submitted future on timeout. Async cancellation remains cooperative. Canonical name, permission, alias uniqueness and schema checks precede invocation. Shutdown cancels outstanding work and bounds loop-thread join. Errors omit endpoints and bodies.
- Geocoding caches only successful public location metadata for 3600 seconds, with 256 FIFO entries under a lock, keyed by source, normalized full query and country context. Return copies. Lazy expiry, eviction and process restart invalidate entries. No conversation, bearer, authorization, flight quote or hotel price cache. The test checks cache hits, mutation isolation, TTL and capacity.
- Liveness reports process response. Readiness checks initialized service, shutdown state, storage, f001 and required table columns. A missing backend or incompatible database yields 503. Optional failures set a degradation flag and leave critical readiness available. Fli probes are serialized, check early exit and poll for up to eight seconds plus individual request time. Only owned children are terminated and reaped. Child credentials are allowlisted. MCP startup is optional with a ten-second outer wait. Readiness does not prove all providers work.
- Telemetry stores fixed event counters and a 2048-record numerical ring in process. HTTP duration and provider elapsed times are independent. Summing parallel durations overstates wall time. Events cover active executions, rejections, database errors, timeouts, retries, replans, SSE disconnects, degraded discovery, cache hits/misses, attempts and token metadata. Missing usage stays null. Existing per-run model traces retain model, attempt, purpose, latency and individual token counts. No hosted telemetry or public diagnostic payload.

## Admission and retention

Keep the default one-hour signed anonymous session, 256 sessions, 30 new sessions per minute per process, 30 requests per session per minute, eight conversations per owner, 24 messages, 6000 summary characters and five saved revisions. In-memory rate windows reset on restart. An active conversation cannot be evicted. Admission excludes saved trip IDs and the transaction also refuses deletion if a trip exists. When all slots are protected the request gets 503. The superseded regression once required silent deletion. Its replacement checks refusal, intact readback, follow-up success, explicit owner deletion and separate disposable conversation eviction. Expiry cleanup and explicit revocation can still remove trips. Refresh loses the in-memory bearer. No localStorage recovery or indefinite retention.

## Live check

The user separately authorized four H14 Groq openai/gpt-oss-120b planner-only attempts. Each allowed at most 12000 estimated input units and 4096 output tokens. No retries, replans, fallbacks, external travel calls or database access. Synthetic requests and original results are in evals/live_h.py and evals/results/live_h.json. Authorization is exhausted.

| Request | Input | Output | Observed outcome |
|---|---:|---:|---|
| DEL to BLR return, two adults |2146|434|Matched |
| Hotel in Kochi, Japan |2147|704|Valid schema, lost country in raw arguments |
| USD 100 to INR |2127|206|Matched |
| Paris hotel and sights |unavailable|unavailable|HTTP 429 before synthetic hotel outage |

Two exact matches among four attempts. Three successful responses accounted for 6420 input and 1344 output tokens, 7764 reported in total. Unknown usage for the fourth remains unknown. Offline replay of the second now passes. There is no live retest or successful live partial-outage evidence.

## Security, packaging and CI

Direct requirements now include [jsonschema 4.26.0](https://pypi.org/project/jsonschema/4.26.0/) and [referencing 0.37.0](https://pypi.org/project/referencing/0.37.0/) with approval. The offline lock refresh changed four lines of dependency metadata. No installations, upgrades or provider changes. uv 0.7.13 checked the lock and 127 installed packages for consistency. scripts/check_release.py compares core package versions to the lock and scans tracked files for sensitive filenames, common key formats, embedded PostgreSQL credentials and unexpected public frontend variables. The scan found no matches. It does not cover every token format, Git history or the provider's secret store. Ignore rules now include local dumps, keys and review outputs.

Installed next and eslint-config-next 16.4.5 and React and React DOM 19.3.0 matched pnpm-lock.yaml. The [Next.js release](https://github.com/vercel/next.js/releases/tag/v16.4.5) documents fixes including cache isolation and image handling. No blanket vulnerability clearance is implied. Recheck advisories and scan the exact container and dependency tree before a public release. The public client uses NEXT_PUBLIC_API_URL only. Keep bearer tokens in memory. Production CORS accepts explicit HTTPS origins. Browser contracts cover link and markup safety. Keep read-only MCP permissions and schema checks. No booking or payment authorization. The [Fli upstream](https://github.com/punitarani/fli) MIT notice was obtained from GitHub license metadata and restored in fli/LICENSE. Exact vendor revision lineage and provider automation rights require review before a public launch.

The Dockerfile uses a Python 3.11 slim Bookworm runtime and [uv locked installation](https://docs.astral.sh/uv/guides/integration/docker/) in a separate stage. One non-root Uvicorn worker binds 0.0.0.0 on PORT, default 10000. No image credentials or startup migration. Restrictive .dockerignore. Tags are versioned but not digest-pinned. Docker and Podman were unavailable. No build, pull or container startup was performed. With infrastructure approval, build from the repository root, inspect layers and runtime UID, migrate an isolated database, pass secrets at runtime, verify probes, check memory and terminate with a request in progress. Confirm the exact base tags and security patches before promotion.

.github/workflows/verify.yml is limited to pull requests and manual checks. It uses PostgreSQL service containers 17.12 and 18, disposable loopback URLs, uv sync --locked, dependency checks, offline suites, Node 22 and the manifest pnpm version with frozen install. No deployment jobs or live keys. YAML parsing and local equivalent checks passed. The workflow was not pushed or run on hosted runners. The local shell reported Node 22.17.1 and pnpm 11.25.0 outside frontend. The project declares pnpm 10.15.1. Hosted runner and clean Linux install remain separate acceptance checks.

## Deployment proposal and approval boundary

This is a proposed runbook. No purchase, cloud database connection, migration, service creation, push or deployment has been authorized. The owner confirmed rotation of the previously exposed Neon password. The secret value was never requested. Cloud credential validity is untested.

| Component | Proposed setup and constraints |
|---|---|
| Vercel | Next.js root frontend, frozen pnpm build. [Hobby](https://vercel.com/pricing) is personal and non-commercial. Pro starts at $20 per month plus applicable usage. [Build limit](https://vercel.com/docs/limits) is 45 minutes. Browser calls the backend directly so SSE bypasses Vercel Functions. |
| Render | [Singapore](https://render.com/docs/regions), one Docker web instance and exactly one worker. [Compute](https://render.com/hosting/docker) lists $7 per month for 0.5 CPU and 512 MB or $25 for 1 CPU and 2 GB. Prefer testing the 2 GB size under load before committing to capacity. Workspace, bandwidth and provider costs are separate. [Free instances](https://render.com/docs/free) can sleep after 15 minutes, share 750 monthly workspace hours and are unsuitable for production. |
| Neon | Existing travel_ai project in [Singapore](https://neon.com/docs/introduction/regions), PostgreSQL 18 reported by owner. Confirm entitlement and compute limits in the dashboard. [Pricing](https://neon.com/pricing) lists 100 CU-hours per free project, usage-based Launch compute at $0.106/CU-hour and storage at $0.35/GB-month. [Free storage](https://neon.com/blog/category/changelog) increased to 1 GB per project. Scale-to-zero and cold connections can affect readiness. Frequent probes can keep compute awake. |

[Render supports SSE](https://render.com/hosting/apis) and documents [HTTP responses up to 100 minutes](https://render.com/articles/why-does-my-render-app-time-out-after-30-seconds). [Deployment timeouts](https://render.com/docs/deploys) include 30 minutes for pre-deploy and 15 minutes for start. [HTTP probes](https://render.com/docs/health-checks) must respond in five seconds. Aim for /ready well inside this limit. Verify proxy flushing, disconnect and reconnect on a real URL. Do not replay failed writes automatically.

1. Review the delta, obtain separate authorization for a release commit, Git push and platform connections. Disable automatic deployment, use an explicitly selected revision. Confirm prices, limits and data processing approval before provisioning.
2. Configure WAYFARER_ENV=production. Set stable random WAYFARER_SESSION_SECRET of at least 32 bytes, WAYFARER_ORIGINS to the exact final HTTPS frontend origin, WAYFARER_MAX_EXECUTIONS=2, WAYFARER_EXECUTION_SECONDS=90, REMOTE_MCP_TIMEOUT=10. Set MODEL_PROVIDER=groq and MODEL_NAME=openai/gpt-oss-120b explicitly. Use backend-only GROQ_API_KEY, GEOAPIFY_API_KEY, WEATHER_API_KEY and approved optional HAS_DATA_API_KEY, APIFY_TOKEN or OBO_API_KEY. Enable only authorized remote endpoints. Never expose these to Next.js. Leave Fli on loopback. Configure NEXT_PUBLIC_API_URL to the HTTPS backend origin before building the frontend.
3. With separate Neon authorization, verify the project, region, major version and exact empty target first. Prefer an isolated empty branch or database with no customer data. Obtain separate approval before creating it. Use WAYFARER_DATABASE_URL with [sslmode=verify-full](https://neon.com/docs/connect/connect-securely) and a trusted CA root such as sslrootcert=system where supported. Validate encryption for the current backend using pg_stat_ssl, server_version, current_database, current_schema, max_connections and schema metadata only. Never enumerate user records. Psycopg 3.3.3 and SQLAlchemy 2.0.48 use a four-connection pool with no overflow, four-second checkout/connect limits and pre-ping. Prefer a direct endpoint for this small deployment and migrations. If a [pooled endpoint](https://neon.com/docs/connect/connection-pooling) is needed, test PgBouncer transaction-mode behavior, prepared statements and independent connection headroom before use.
4. Confirm backup, restore point, schema ownership and Alembic history. Stop on drift. Only after explicit migration approval run alembic upgrade head once on the authorized direct target. Verify alembic current returns f001 and required tables and constraints exist. Do not run test fixtures, downgrade or truncate on Neon. No new H migration is needed on compatible f001.
5. Deploy backend first. Verify HTTPS /health and /ready, optional provider degradation and database cold starts. Build frontend with its public API origin, deploy and verify allowed and disallowed CORS origins. With explicit write and provider approvals use only new synthetic sessions for trip creation, isolation, streaming, restart, revision and deletion checks. Confirm timeouts and revocation. No working public URL has been issued.
6. On failure stop traffic, roll back frontend and backend to compatible prior revisions, preserve the signing key and database. Review migration compatibility before reopening. Any data restore requires separate approval and a verified target. Do not use a destructive downgrade as automatic rollback.

## Verification and reproducibility

Windows x64 with Python 3.11.13. Both PostgreSQL clusters were disposable EDB Windows installations with SHA-256 checked against [published checksums](https://www.enterprisedb.com/download-postgresql-binaries), SCRAM, loopback binding, database wayfarer_test, separate ports and per-test generated schemas. No production database or existing user data was used.

| Local version | Port | Archive SHA-256 | Migration | Checks |
|---|---:|---|---|---|
|17.12|55483|a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08|f001|Full suite and browser |
|18.7|55484|c9bf7cec5fc3943bd89a3212db22d23394b1b14fa021432395bd1cbd05e77347|f001|12 persistence, 5 API and 330 core |

This establishes local PostgreSQL 18.7 behavior for the tested driver, transactions, schema, ownership and restart paths. Neon networking, cold starts, permissions, pooled transport and certificate verification remain pending. The 18.7 repeat exposed a timer-dependent regression assertion. After verifying truncated backoff separately, the test now explicitly sets an expired deadline for the independent replan and model checks. No production timeout behavior was relaxed.

| Final suite | Passed | Exit |
|---|---:|---:|
| Core including eight qualified-location and ten operational cases |330|0|
| API |5|0|
| Offline specialists |61|0|
| Persistence |12|0|
| LLM and deterministic evaluation |33|0|
| Frontend contracts |18|0|
| Total distinct automated tests |459|0|

No xfails. One live specialist case intentionally deselected. A Starlette TestClient deprecation warning remains. The benchmark and repeated 18.7 checks are separate from this total. TypeScript, lint, normal production build, Chrome against the loopback production build, uv lock --check, uv pip check and tracked-file checks exited 0. Chrome used synthetic tools and real local PostgreSQL with two FastAPI restarts, saved revisions, SSE and revocation. The raw results in evidence include deliberately failing H0 and replay tests under filenames ending in red. The unchanged evaluation dataset still produces 31/34 end-to-end successes including three correct abstentions without success credit. The results match the checkpoint under JSON equality. Sorting invocation keys removes prior nondeterministic ordering.

Set PYTHON_DOTENV_DISABLED=1 and UV_OFFLINE=1 for installed offline checks. Set WAYFARER_TEST_DATABASE_URL only for a disposable migrated loopback PostgreSQL database named wayfarer_test. The frontend browser fixture also requires that database. Run the loopback build with NEXT_PUBLIC_API_URL set to http://127.0.0.1:18083, then restore the normal environment for the last build.

```text
uv run --no-sync pytest tests/persistence/ -q --tb=short
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
uv run --no-sync pytest tests/test_api_endpoints.py -q
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
uv run --no-sync pytest tests/llm/ -q --tb=short
uv run --no-sync pytest tests/regression/benchmark_operations.py -q --tb=short
uv run --no-sync python scripts/check_release.py
cd frontend
node --test tests/contracts.mjs
pnpm exec tsc --noEmit
pnpm lint
pnpm build
node tests/browser.mjs
pnpm build
```

Status is partial for the full release gate. Remaining items include a hosted CI run, container execution, cloud approvals and smoke tests, real provider transport and cost verification, and a separately approved live retest if desired. Do not promote the synthetic timing results as production capacity or claim that the live model now preserves every qualifier.
