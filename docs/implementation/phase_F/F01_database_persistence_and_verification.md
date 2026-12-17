# Phase F — durable application state

Baseline: approved Phase E checkpoint a8b38ef57d4eb52742293cab8f7ef486295fe43b on feature/wayfarer-v2-reliability. The accepted archive and each staged file matched, including the deletion in the patch. No old branch merge.

## Schema decision before implementation

One backend process. The database owns identities and committed data. A runtime lock protects admission, per-owner counters, expiry cleanup and conversation reservations. Worker futures, SSE queues and request graphs remain local. One short transaction loads a fresh memory object. All provider work occurs outside transactions. The final transaction validates ownership again and commits the retained history, summary, saved trip and revision together before the caller gets a successful result. Discard the private working copy on any exception. A disconnected client can leave a successful worker running and its completed result may be saved. No provider replay.

| Table | Key and lifecycle |
| --- | --- |
| sessions | Random 48-hex owner primary key, issued and indexed expiry UTC times, nullable revocation time. No bearer or signing key. |
| conversations | UUID primary key, required owner FK with cascade, owner and last activity index, summary text and boundary relative to retained history. |
| messages | Conversation FK with cascade, ordered position unique per conversation, stable message identifier, role, text and time. Retained window of 24 messages and summary of 6,000 characters. |
| trips | Full trip ID primary key, unique conversation FK with cascade. Creation time and original request identity. Ownership follows the conversation. |
| trip_revisions | Trip FK with cascade, monotonically increasing revision number unique per trip, unique originating request, time and sanitized JSON snapshot. Keep five recent snapshots. |

The first trip defines the saved identity. A successful follow-up with a substantive structured itinerary can add a revision. Reuse the saved ID in the stored envelope and nested snapshot. Keep original request metadata separate from the returned structured plan. Never merge previous quotes. Failed updates and no-match results cannot become successful revisions. A suggestion can display temporarily in the current workspace. Reopening shows the newest saved revision.

## Browser and graph decisions

Retain the Phase E in-memory bearer. Each tab has independent credentials and refresh drops access. Same-origin script compromise can still issue requests or steal an in-memory token. Explicit authorization headers limit ambient cross-site credential submission. A Secure HttpOnly cookie could share refresh and tab identity and reduce script access to the credential, but would require CSRF protection, origin validation, SameSite decisions and credentialed CORS for separate origins. A same-origin backend-for-frontend could hold tokens server-side with similar cookie defenses and extra deployment infrastructure. All designs require server expiry and revocation checks. No browser auth migration here.

LangGraph 1.2.7 and langgraph-checkpoint 4.1.1 remain installed. Keep MemorySaver and the coordinator's per-thread finally cleanup. Persistent graph snapshots would store intermediate prompts and tool state and require a separate expiry policy. Crash recovery would also require authorization at resume time, fencing and idempotency for external calls. There is no interrupted workflow resume requirement. Reconstruct committed context only and start a fresh execution plan. See [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence). The older branch's session factory and checkpoint lifecycle informed the design. Avoid global fallback storage and automatic table creation.

## Approved stack and deployment

Windows x64, Python 3.11.13. No existing PostgreSQL or Docker runtime was found. Used the approved [EDB Windows binaries](https://www.enterprisedb.com/download-postgresql-binaries) postgresql-17.12-4-windows-x64-binaries.zip. Verified SHA-256 a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08 against EDB. PostgreSQL 17.12 ran with SCRAM on 127.0.0.1 port 55483, 32 MB shared buffers and 20 connections. The disposable cluster, credentials and runtime were removed after testing. No SQLite fallback or access to the historical database.

The approved [SQLAlchemy 2.0.48](https://pypi.org/project/SQLAlchemy/2.0.48/), [Alembic 1.18.4](https://pypi.org/project/alembic/1.18.4/) and [psycopg with binary 3.3.3](https://pypi.org/project/psycopg/3.3.3/) work with the installed Python. uv also resolved psycopg-binary 3.3.3, greenlet 3.5.6, Mako 1.4.3, MarkupSafe 3.0.4 and tzdata 2026.6. Unchanged [LangGraph](https://pypi.org/project/langgraph/1.2.7/) and [checkpoint](https://pypi.org/project/langgraph-checkpoint/4.1.1/). See the [PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html) and [Alembic guide](https://alembic.sqlalchemy.org/en/latest/tutorial.html).

Set WAYFARER_DATABASE_URL externally. Use persistent storage, TLS with server identity verification, restricted privileges, a separate migration role, backups and a connection budget. Keep WAYFARER_SESSION_SECRET stable and high entropy (at least 32 bytes). Use WAYFARER_ENV=production and WAYFARER_ORIGINS. Development without a secret generates a temporary signing key and loses access on restart. Production requires database credentials and the signing key. Run one backend process and one replica. Additional workers would need shared admission, locking and rate control.

Run `uv run --no-sync alembic upgrade head` before startup. The versioned relational model is defined directly in app/database/migrations/versions/f001_application.py. Startup checks f001 and the tables. Shutdown drains workers and disposes the engine. Parameterized synchronous SQLAlchemy Core uses one transaction-scoped connection per operation, pool 4, no overflow, pre-ping, 4 second connection/pool timeout and 5 second statement timeout. HTTP handlers offload blocking admission. A slow database can delay unrelated admissions because the process lock serializes short state transitions. The older branch's models, session factory and checkpoint manager were inspected read-only. No global mutable database session or alternate engine.

## Implemented policies

- HMAC-SHA256 v1 tokens require signature, issuance, interval, owner, stored expiry and revocation checks. Persist normalized user goals, assistant messages, summaries and sanitized public responses. Exclude raw bearer credentials, provider headers, signing keys, raw payload fields, graph checkpoints and separate execution logs. User-entered text and trip plans can contain personal information. Protect stored data and backups.
- Admission creates an empty conversation, preserving retry under the issued ID after a failed first stream. At capacity the oldest idle conversation and its trip are evicted at admission, even if generation later fails. Default limits are 8 conversations per owner and 256 sessions, configurable up to 32 and 4096. Busy reservations survive client disconnect. Request counters reset on restart.
- Indexed cleanup runs on session issuance and every minute, up to 16 revoked and 16 expired owners per sweep, excluding owners with active workers. Access ends immediately on expiry or revocation. Physical cleanup follows separately. Revocation commits before acknowledgment. DELETE /api/v1/trips/{trip_id} checks ownership and cascades through the conversation, messages, saved trip and revisions. Busy returns 409 and inaccessible returns 404. Logical deletion does not remove external backups.
- Timestamps use timestamptz and UTC inputs. UUID message IDs and creation times survive window shifts. Position is unique per conversation. Store the current window and relative summary boundary atomically. last_request starts with the conversation UUID, then tracks the last committed request for immediate duplicate-write rejection. This is no general client idempotency guarantee. Workers always reload committed memory. Exceptions discard their working copies. SQL failures produce sanitized 503 responses or terminal SSE errors. Oversized and unserializable results cannot commit.
- GET /trips sorts by recent conversation update then ID. Limit 1–32 (default 32), offset 0–32. My Trips shows original destination and duration with the latest saved time and revision. Authenticated GET /trips/{trip_id} restores the latest snapshot and its conversation. Abortable reads ignore superseded responses. Session changes clear history.
- POST /chat and /chat/stream accept optional strict boolean save_revision (default false). The frontend exposes a checkbox. Only explicitly requested complete or partial responses with an itinerary and existing saved trip append a revision. revision_saved reports the outcome. Other successful chat messages still advance memory. Live suggestions have separate extraction IDs. Saved revisions retain original form labels and stable trip IDs while replacing the structured plan and narrative. No prior quote or latency carryover. The UI opens the latest revision only.

## Verification on 17 December 2026

Set WAYFARER_TEST_DATABASE_URL externally to a dedicated postgresql+psycopg URL on 127.0.0.1 with database wayfarer_test and no query options. Each API or persistence test creates, migrates and drops its own random schema. The browser uses the migrated default schema of this disposable database. Never use a production database for these commands.

```powershell
uv add "SQLAlchemy==2.0.48" "alembic==1.18.4" "psycopg[binary]==3.3.3"
$env:UV_OFFLINE="1"
$env:PYTHON_DOTENV_DISABLED="1"
$env:PYTHONIOENCODING="utf-8"
$env:WAYFARER_DATABASE_URL=$env:WAYFARER_TEST_DATABASE_URL
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
uv run --no-sync pytest tests/persistence/ -q --tb=short
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
uv run --no-sync pytest tests/test_api_endpoints.py -q
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
Set-Location frontend
$env:NEXT_TELEMETRY_DISABLED="1"
node --test tests/contracts.mjs
pnpm exec tsc --noEmit
pnpm lint
$env:NEXT_PUBLIC_API_URL='http://127.0.0.1:18083'
pnpm build
node tests/browser.mjs
# Fresh frontend shell with normal API configuration
$env:NEXT_TELEMETRY_DISABLED="1"
pnpm build
```

All final commands above exited 0. Initial red tests before implementation exited 1 (red_ui.txt, 16 passed and 2 failed, red.txt, 1 failed). See evidence/ in the review ZIP. Empty migrate.txt and type.txt indicate silent success.

| Evidence | Result |
| --- | --- |
| migrate, restart | Empty database upgraded to f001 (head). Independent schemas also exercised downgrade to base, startup rejection and re-upgrade. |
| persist | 11 passed including fresh lifespans, expiry, revocation, tampering, cross-owner denial, summary and order restoration, null fares and provenance, revisions, duplicate storage, retention and deletion. Real SQL constraint failures after memory writes and during initial trip creation rolled back. Also exercised unavailable storage, active deletion, independent conversations and oversized output. |
| suite, api, spec2 | 312 + 5 + 61 passed. One live test deselected, zero xfails. Existing Starlette TestClient deprecation warning. Specialist logs include intentional provider outages. |
| unit, lint, type | 18 frontend tests passed. ESLint and TypeScript passed. |
| buildlocal, production | Both Next builds generated four static pages. |
| e2e | Next production server, Chrome, Uvicorn and real PostgreSQL. Existing synthetic coordinator journey plus a separate real LangGraph journey with synthetic model and provider boundaries. |

407 automated tests passed plus the browser journey. The graph ran in fresh FastAPI processes 32016, 12820 and 23968. One open tab created two plans, reloaded the earlier one through My Trips after restart, showed a partial budget, checked prior context in the synthetic planner, received SSE progress, explicitly saved a revision and switched plans after a second restart to verify v2. See [history](../../../evidence/history.png), [restored budget](../../../evidence/restored.png), [revision list](../../../evidence/revisions.png) and [reopened revision](../../../evidence/revision.png).

A separate check ran the synthetic Agent from tests/persistence/test_persistence.py with FastAPI TestClient in independent Python processes. The first issued a session, created a trip and saved a revision. Between processes the isolated cluster underwent pg_ctl restart and an additional stop/start to release a Windows output pipe. Alembic reported f001 (head). With the same external signing key and original bearer held in memory, the second process retrieved the owned revision, checked a null total, continued to six messages and revoked the session. See evidence/restart.txt.

No live supplier, LLM, production deployment, browser refresh recovery or distributed execution was tested. Phase F is uncommitted.
