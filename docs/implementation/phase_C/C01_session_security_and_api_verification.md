# C01 — Session security and API verification

**PASS for offline single-process backend scope.** Browser integration, live providers, distributed execution and production deployment are unverified. The frontend needs Phase E changes before it can call the protected API.

## Checkpoint and scope

On feature/wayfarer-v2-reliability all 61 non-evidence entries in the accepted Phase B ZIP matched their workspace SHA-256 hashes. The approved local checkpoint dfb5cf63e4167d0e5f2f519caafa858e2259e833 contains 42 A/B files (+1061, −199) above 774ce693caee94ca599356b606b1d48ef281450a. Its staged diff was checked before commit. No push. Phase C is unstaged. The ZIP includes the exact checkpoint list, A/B patch, cumulative production diff and separate Phase C patch including new files.

## What failed and what changed

- ISSUE-01/16/18. A real second planner saw the first thread's marker. Chat allocated a coordinator on import while trips created another lazily. Anonymous POSTs entered the graph, and the trip store was global. Lifespan now creates one injectable Orchestrator and CoordinatorAgent. A signed visitor owns server-issued conversations. Each entry contains one ConversationMemory, busy flag and optional trip. The CLI has a separate bounded trusted local context. Trip creation returns a trip ID and conversation ID. Chat can reuse that context. Chat extraction IDs are synthetic result identifiers and do not create saved trips. Only a POST to trips saves a trip.
- ISSUE-17/19. The old overlapping call returned 200. Admission under one short process lock reserves a conversation and global capacity before submitting synchronous work. Same-conversation overlap gets 409, other conversations can run in parallel. The worker's finally block releases capacity on success and failure. An HTTP waiter cannot cancel submitted work. Conversation context survives, while per-turn MemorySaver checkpoints, writes and blobs are deleted after graph execution. Rejected plans and retries still use the existing Phase B workflow.
- ISSUE-03. Queue instrumentation recorded worker-thread writes for tasks 0, 1 and 2. ProgressBridge now uses call_soon_threadsafe. A semaphore limits pending callbacks plus buffered progress to 32. Excess progress drops, and a separate queue slot guarantees terminal delivery. Only the loop mutates the queue. Disconnect closes delivery without releasing a live reservation. This is task progress, not LLM tokens.
- ISSUE-08. The existing combined-invalid case and independent field checks now pass without xfail. Whitespace-only, oversized, extra, inconsistent and nonfinite inputs fail validation. Invalid fields and raw exception text are excluded from public errors.
- ISSUE-10. The old fuzzy alias executed an unapproved synthetic operation. Exact discovery names and explicit aliases now resolve to one registered object. Duplicates, ambiguity, mismatched names, unauthorized agents and sensitive operations fail closed. Both requested and canonical names must be permitted. The existing MCP adapter provides JSON Schema. Validation uses the installed jsonschema and referencing packages with remote resolution disabled, or strict Pydantic validation. A 16 KiB serialized-argument limit applies. Confirmation cannot expand permissions. Tests assert zero invocations on denial and one on legitimate Fli and HasData operations. The flight wrapper no longer selects arbitrary matching substrings or reboots discovery after lifespan initialization.
- The former trip-demo test now creates a synthetic trip through the protected API before retrieving it. No production record was seeded.

## Session and deployment contract

The Next.js client uses NEXT_PUBLIC_API_URL and currently sends JSON without credentials. Separate origins and deployment uncertainty favor a non-cookie Authorization header. Use HTTPS. POST /api/v1/session returns token and expires_at. Send only Authorization with the value Bearer followed by a space and the token. DELETE /api/v1/session revokes the server record. The strict ASCII v1 envelope contains a 192-bit random owner, issue and expiry Unix seconds, and HMAC-SHA256 hex over the preceding dot-separated fields. Header length is capped at 160. Constant-time verification precedes time, TTL, registry and revocation checks. A restart invalidates all sessions. A stolen bearer grants access until expiry or revocation. Keep tokens in memory and out of URLs, logs and persistent browser storage. No ambient cookie, no cookie CSRF flow. CORS does not grant access. See [OWASP REST security](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) and [session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).

- Set WAYFARER_ENV=production, WAYFARER_SESSION_SECRET to a fresh high-entropy value of at least 32 bytes, and WAYFARER_ORIGINS to comma-separated exact HTTPS origins. No production origins are allowed by default. Development is the default mode, generates an ephemeral key when absent, and permits localhost and 127.0.0.1 on port 3000. Credentials mode is disabled. Allow Authorization and Content-Type, expose X-Request-ID. Provider configuration remains required for a live launch.
- Under /api/v1, POST /trips, GET /trips, GET /trips/{trip_id}, POST /chat and POST /chat/stream require the bearer. Unknown and foreign resources both return 404. IDs are full random UUIDs. The trip ID uses a trip- prefix. Chat accepts message and optional conversation_id. Omit the ID for a new conversation. POST /chat/stream takes the same JSON. GET streaming is retired with 405. Replace EventSource with fetch plus an SSE parser in Phase E. Health and readiness expose no upstream diagnostics.
- Connected streams emit start, progress events, exactly one final_response or error, then [DONE]. JSON events share conversation_id and request_id. Public HTTP errors contain code, message, request_id and retryable. Missing/invalid sessions return 401, invalid inputs 422, excessive body size 413, rate exhaustion 429 and capacity exhaustion 503.
- The API Loguru sink emits only time, severity and source location for warnings and errors. Access and selected transport loggers are restricted. Progress omits provider errors and model descriptions. Structured output removes raw provider fields, recognized credentials and sensitive URLs before caching or delivery. These filters do not guarantee detection of arbitrary secrets in free text. Configure upstream proxy logs and third-party tracing separately and keep tracing disabled for private requests. Treat generated Markdown and links as untrusted in Phase E.

## Explicit application limits

| Variable | Default | Maximum |
| --- | ---: | ---: |
| WAYFARER_SESSION_TTL (seconds) | 3600 | 86400 |
| WAYFARER_REQUESTS_PER_MINUTE per visitor | 30 | 600 |
| WAYFARER_SESSIONS_PER_MINUTE globally | 30 | 600 |
| WAYFARER_MAX_EXECUTIONS | 4 | 32 |
| WAYFARER_MAX_SESSIONS | 256 | 4096 |
| WAYFARER_MAX_CONVERSATIONS per visitor | 8 | 32 |

All settings are positive integers. Expired records are pruned on activity and shutdown. A full visitor history evicts the oldest idle conversation and its trip. Active entries remain pinned. No separate unbounded lock registry. CLI retains 32 threads. Each memory retains 24 messages and 6000 summary characters after a turn. Serialized responses are capped at one million JSON characters. These are count and size bounds, not a guarantee of low peak memory.

HTTP bodies are limited to 32768 bytes including chunked input. Message 4000, notes 2000, destination 200 and origin 160 characters. Days 1–31, positive optional budget up to 1 billion, uppercase Babel currency codes excluding XXX and XTS. The nine-person demo cap aligns with the existing OctoTrip wrapper clamp. Require at least one adult. Missing traveler totals derive from components, missing adults derive from a supplied total. Children and infants are nonnegative and count toward the total. ISO calendar dates and day-abbreviated month-year are supported. Dates may be omitted. End requires start. Day count is inclusive as in HeroPlanner. Omitted days derive from a date pair or default to seven. One-way trips cannot specify a return. Phase E must stop synthesizing a return for one-way input and avoid inconsistent fallback dates. Cabin and stop codes match the flight wrapper. These are application policies, not universal airline rules.

Each proposal is limited to 32768 characters and 16 tasks with a 32-task total including history and generated discovery work. Existing three replans and three executor attempts remain. Process-local state requires one backend worker. No distributed locking, durable storage or forced sync cancellation. Hung operations can occupy reservations and delay shutdown. Phase H needs cooperative deadlines. Public session issuance still needs edge-level abuse controls for deployment. Live MCP names and provider schema compatibility were not exercised.

## Verification evidence

The trip marker appeared only in the creator's intended follow-up planner prompt. Two owners' real graphs met at a barrier without crossed prompts or SSE output. The original Phase B runtime, invalid and mixed traces all reached 0 → 1 → 2 → 3. Checkpoint collections were empty after completion. Expiry during a blocked call prevented reuse of its capacity until worker exit. Shutdown cleared the registry and issuance history.

The final run recorded start → progress 0 → progress 1 → progress 2 → final_response → [DONE]. Under a 100-callback burst the connected consumer observed 40 progress events before error and 44 before success. Delivery counts depend on draining speed. A deterministic two-slot test retained the first two updates and terminal event. An ASGI disconnect left one worker reserved, rejected overlapping stream and chat with 409, rejected a trip at global capacity with 503 and allowed a new stream after release. Background thread and queue instrumentation verified loop ownership.

All runs used UV_OFFLINE=1, PYTHON_DOTENV_DISABLED=1, PYTHONIOENCODING=utf-8 and the installed environment. The harness guards HTTPX, Requests, curl-cffi, sockets, MCP discovery and Model invocation. Both Fli startup boundaries and provider clients were mocked. One intermediate continuity test omitted the automatic attraction mock. The transport guard stopped it before transmission and failed verification. The corrected test asserts that fake executor call. No live provider or LLM invocation. Application fixtures do not constitute OS network isolation.

### Final commands and output

```text
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
212 passed, 2 xfailed, 1 warning in 5.25s
exit 0

uv run --no-sync pytest tests/test_api_endpoints.py -q
5 passed, 1 warning in 1.18s
exit 0
```

Both warnings concern Starlette's HTTPX TestClient deprecation. Zero unexpected failures or blocked offline checks. Only ISSUE-04 (five adults allocated two rooms) and ISSUE-09 (same-currency conversion performs a mocked GET) remain strict Phase D xfails. No dependency changes.

The ZIP holds raw logs and the command inventory. Initial controls recorded 53 failures and nine passes plus two separate streaming failures. After fixes the targeted run passed 61 checks with --runxfail. Additional tests exposed unfiltered structured output, repeated flight startup and unbounded issuance. The concurrent-stream assertion was corrected to count parsed terminal events rather than occurrences of a nested field name.

## Complete Phase C file inventory

Production

- app/agents/coordinator_agent.py
- app/agents/flight/agent.py
- app/agents/graph_nodes.py
- app/agents/planner_subgraph.py
- app/agents/response_agent.py
- app/api/security.py
- app/api/v1/endpoints/chat.py
- app/api/v1/endpoints/health.py
- app/api/v1/endpoints/trips.py
- app/main.py
- app/mcp/remote/manager.py
- app/mcp/remote/permissions.py
- app/memory/conversation_memory.py
- app/services/orchestration.py
- app/utils.py

Tests

- tests/conftest.py
- tests/regression/test_api_boundaries.py
- tests/regression/test_mcp_authorization.py
- tests/regression/test_request_validation.py
- tests/regression/test_session_isolation.py
- tests/regression/test_streaming.py
- tests/test_api_endpoints.py

Review

- docs/implementation/IMPLEMENTATION_CONTEXT.md
- docs/implementation/phase_C/C01_session_security_and_api_verification.md
- wayfarer_phase_C_delta.patch
- wayfarer_phase_C_codex_review.zip
