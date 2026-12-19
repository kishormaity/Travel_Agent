# H02 | Final Phase H acceptance

**Offline engineering PASS. Overall release PARTIAL.** Branch feature/wayfarer-v2-reliability at ed17d0fdadcd33625b0262a4c039c46f83fbefc5. Uncommitted review delta, no push. Original H archive SHA-256 27AAB4AD8ED0C5D1E6C19C0955040C181B5DFFB5628BB5B84AE625E0D48010BC. H01 is historical. H02 supersedes its totals and readiness behavior. No changes to database schema, package versions, lockfiles or model/provider selection during final acceptance.

## Correction register

1. **H-FIX-01 PASS within the supported grammar.** Seven failures before changes in evidence/wayfarer_HF_red.txt include lost extraction, missing comma, wrong city, conflicting country and conflated names. The same seven passed in HF_geo. The final tests/regression/test_final_acceptance.py adds region, airport, follow-up and compiled graph coverage. Match short English location clauses with Babel territory names, UK/USA, optional comma-delimited region and selected standalone states. Use explicit user history only on recognized follow-ups. Match each city proposal uniquely or invalidate it before dispatch. Airport correction uses existing mappings, including a consistent explicit alternate airport. An unsupported mapping or conflicting explicit code requires clarification. Keep qualified labels through generated places, route, hotel, weather and structured output. This is bounded pattern recognition. Unsupported syntax, translations, ambiguous place names, provider metadata and longer conversations beyond retained memory still need human review.
2. **H-FIX-02 PASS.** Async /health requires no database or MCP. /ready shares one in-flight thread check per lifespan including pool checkout, migration f001 and table compatibility. Each waiter gets at most two seconds for the check subject to event-loop scheduling. No completed result cache. Return generic 503 for unavailable, expired or shutting-down storage. Late thread work drains independently, including at shutdown. The graph deadline starts at middleware entry on POST trips/chat/stream, includes request read, authentication, lock and reservation. After stream start the terminal handler uses the same monotonic expiry. Admission refuses late work and only worker completion frees submitted capacity. No thread cancellation guarantee. A synchronous transaction already in progress can finish after timeout. Check history before retrying. An intermediate timer cleanup bug returned 500 on error paths. Disarming the timer reference before error serialization restored expected responses. Persistence and core reruns passed on both servers.
3. **H-FIX-03 PASS offline.** See H03 for actual priorities and stale comments. WAYFARER_DISABLED_PROVIDERS is a comma-separated startup list, empty by default. H04 lists all values. Guards cover child startup, connection construction, discovery, cached names, authorized aliases, direct HTTP calls and polling. Optional degradation leaves storage readiness available. Existing allowlist blocks mutations even under user confirmation.
4. **H-FIX-04 PASS.** One lock and monotonic rolling 60-second queues per process. WAYFARER_MODEL_ATTEMPTS_PER_MINUTE and WAYFARER_TRAVEL_ATTEMPTS_PER_MINUTE default to 30/90 outside development. Supported limits 1 to 100000, zero disables in development only (default). Count each application model attempt, MCP invocation and specialist HTTP request before dispatch, including fallbacks, retries and polls. A shared event propagates exhaustion across worker contexts even when a specialist handles an exception. Public HTTP 429 or SSE rate_limit, 503 busy capacity, 504 timeout. Existing per-session, issuance and concurrent graph bounds remain. Local cached operations, discovery, probes, transport handshakes and internal upstream retries are outside these counters. Restart resets them. Separate processes multiply allowance. No durable billing guarantee.
5. **H-FIX-05 PASS for research.** H03 covers eight integrations, cost exposure and bounded future requests. No live discovery or calls.
6. **H-FIX-06 PASS for offline review.** H03 records the original four attempts and separate two-attempt proposal. No new Groq calls. The live JSON is byte-identical.
7. **H-FIX-07 BLOCKED for execution.** No Docker, Podman or nerdctl available. Static inspection confirmed Python 3.11, locked builder, restricted context, UID 10001, runtime secrets, one worker, child loopback, readiness and shutdown handling. See procedure below.
8. **H-FIX-08 PASS locally, hosted pending.** Parsed workflow, checked read-only checkout, PR/manual triggers, isolated Postgres 17.12 and floating 18 matrix, locked uv, frozen pnpm, tests, tracked-file scanner and builds. No deployment job or provider credentials. No actionlint or hosted run. Static checks cannot guarantee service images or runner compatibility.

## Results

| Suite | Previous | Final | Exit |
|---|---:|---:|---:|
| Core including regression |330|352|0|
| API |5|5|0|
| Specialists |61|61|0|
| Persistence |12|12|0|
| LLM including evaluation |33|33|0|
| Frontend |18|18|0|
| Total |459|481|0|

Zero final failures or xfails. One live specialist case deselected. Starlette TestClient deprecation warning remains. The PostgreSQL 18.7 repeat adds 369 checks outside this total (12 + 352 + 5). Both EDB archives matched published SHA-256 and ran SCRAM loopback-only clusters with f001. Disposable schemas only. No Neon access. TypeScript, lint, both production builds, Chrome with two real backend restarts and synthetic providers, uv lock consistency, pip check, frontend direct dependency comparison and tracked-file checks passed. The security scanner has limited patterns and scope. Empty tsc output indicates a silent successful run.

Unchanged v1 dataset and JSON-equivalent results against the reviewed H archive. Schema and DAG each 38/38, required-tool recall 32/32, precision 48/48, arguments 33/33, constraints 31/31, completion 46/48, dependency 1/1, budget and provenance each 10/10, failure handling 6/6, replan limit 34/34, supported claims 59/59, uncertainty 7/7, isolation 1/1. End-to-end 31/34 with three expected abstentions excluded from success credit.

## Reproduction

Use the installed locked Windows environment with a fresh isolated wayfarer_test database. The archive includes evidence/wayfarer_HF_commands.txt, including cluster initialization, test commands and structural verification. Only the seven original cases existed for the red and initial green runs. The HF_target intermediate file contains 19 tests. Final HF_core includes all 22. Files with suffix 18 use the second cluster. Both separate benchmark tests are excluded from suite totals. See SHA256SUMS for the inventory. Validate patch against the clean base index with git apply --cached --check wayfarer_phase_H_delta.patch and current files with git apply --reverse --check wayfarer_phase_H_delta.patch.

## Future container acceptance only

Run after separate image and execution approval in a clean disposable checkout of the reviewed candidate. If starting from ed17d0f apply the reviewed patch once first. Use a fresh POSIX shell with tracing disabled and unused resource names. Internal network, ephemeral credentials and development mode are for the isolated non-TLS database only. Production TLS requires separate verification. No external provider calls.

~~~sh
set -eu
docker build --pull --no-cache -t wayfarer:h .
docker history --no-trunc wayfarer:h
docker run --rm --entrypoint id wayfarer:h -u
docker network create --internal wf-h
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export WAYFARER_SESSION_SECRET="$(openssl rand -hex 32)"
PW="$POSTGRES_PASSWORD"
export WAYFARER_DATABASE_URL="postgresql+psycopg://postgres:$PW@wf-db:5432/wayfarer_test"
export WAYFARER_ENV=development REMOTE_MCP_ENABLED=false GROQ_API_KEY=offline-placeholder
docker run -d --name wf-db --network wf-h -e POSTGRES_PASSWORD -e POSTGRES_DB=wayfarer_test postgres:18.7
for i in $(seq 1 30); do docker exec wf-db pg_isready -U postgres -d wayfarer_test && break || sleep 1; done
docker run --rm --network wf-h -e WAYFARER_DATABASE_URL -e WAYFARER_ENV wayfarer:h alembic upgrade head
docker run -d --name wf-api --network wf-h --cpus=1 --memory=2g -e WAYFARER_ENV -e WAYFARER_DATABASE_URL -e WAYFARER_SESSION_SECRET -e REMOTE_MCP_ENABLED -e GROQ_API_KEY wayfarer:h
docker exec -i wf-api python - <<'PY'
import time, urllib.request, json
def get(port,path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/{path}",timeout=3) as r:
        return json.load(r)
for _ in range(40):
    try:
        if get(10000,"ready")["status"]=="ready":
            break
    except OSError:
        pass
    time.sleep(1)
else:
    raise RuntimeError("startup failed")
print(get(8001,"health"), get(10000,"health"), get(10000,"ready"))
for _ in range(20):
    assert get(10000,"ready")["status"]=="ready"
PY
docker stats --no-stream wf-api wf-db
docker top wf-api
docker stop -t 110 wf-api
docker inspect --format '{{.State.ExitCode}} {{.State.OOMKilled}}' wf-api
docker rm -v wf-api
docker rm -fv wf-db
docker network rm wf-h
unset POSTGRES_PASSWORD WAYFARER_SESSION_SECRET WAYFARER_DATABASE_URL GROQ_API_KEY WAYFARER_ENV REMOTE_MCP_ENABLED
~~~

Check UID 10001, lock output, loopback child and graceful termination. Review unfiltered layer contents privately with an approved scanner in addition to history. Capture docker stats during the probe loop and repeat with a bounded synthetic graph fixture and in-flight shutdown before sign-off. Repeat with postgres:17.12. These commands have not been executed.

## Synthetic performance comparison

Windows AMD64, Python 3.11.13, local PostgreSQL 17.12. Each test uses two warm-ups and twenty measured samples. Milliseconds, median / nearest-rank p95. Original final.json remains intact. See acceptance.json for new raw values and environment. The supplement measures an enabled quota window, qualification of one hotel task, and a full in-process TestClient readiness request including SQL.

| Operation | H final | Acceptance |
|---|---:|---:|
| planner | 6.949 / 7.361 | 7.521 / 8.639 |
| validation | 0.019 / 0.024 | 0.031 / 0.054 |
| schedule | 0.015 / 0.029 | 0.038 / 0.073 |
| response | 5.387 / 5.764 | 5.527 / 5.733 |
| graph | 52.582 / 55.409 | 69.067 / 73.657 |
| two_requests | 66.363 / 71.286 | 96.242 / 100.658 |
| legs | 41.102 / 41.589 | 41.015 / 41.189 |
| rate | 29.579 / 31.389 | 42.079 / 46.12 |
| recover | 44.868 / 49.588 | 54.035 / 56.816 |
| currency | 29.325 / 30.353 | 37.697 / 40.239 |
| db | 0.73 / 0.852 | 0.951 / 1.074 |
| discovery | 16.587 / 18.336 | 19.8 / 23.88 |
| mcp | 16.752 / 18.242 | 12.232 / 17.907 |
| canonical_location | 0.002 / 0.005 | 0.004 / 0.005 |
| charge | new | 0.0013 / 0.0023 |
| qualify | new | 0.0317 / 0.0465 |
| ready | new | 6.3116 / 8.0626 |

Graph median rose 31% and concurrent pair median 45%. Graph peak traced Python bytes rose from 285705 to 290120. Parallel flight legs were stable and MCP median improved. The graph fixture bypasses HTTP readiness. Isolated quota and qualification timings are small relative to the observed increase. Unchanged database and scheduling paths also varied. These runs cannot separate host load, runtime variability and graph overhead. Keep the slowdown open for a controlled alternating comparison on the same idle host before sizing. No throughput or cloud latency claim.
