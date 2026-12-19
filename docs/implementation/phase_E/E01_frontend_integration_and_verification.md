# Phase E — Frontend integration and verification

17 December 2026 · feature/wayfarer-v2-reliability · local independent review

## Baseline and single-stay prerequisite

The approved 40-file Phase D checkpoint is `17e25b4c0ae2ac9946de403c3891fe453971114e`, “Checkpoint Phase D travel data correctness and pricing provenance”. See [D01](../phase_D/D01_travel_data_correctness_verification.md), [C01](../phase_C/C01_session_security_and_api_verification.md) and evidence/checkpoint.txt. The E patch starts after that commit. No backend production source changed in E.

The Jaipur regression reproduced the INR 44,000 complete estimate despite two nights missing from March 1–5, 2027. The original budget test run had 2 failures, 33 passes. The correction retains the INR 7,600 hotel quote and INR 44,000 known subtotal, marks accommodation partial and leaves the total, difference and verdict null. Dated required hotel searches take priority, including expressly shorter stays. Without an explicit window, dated overnight travel constrains coverage. Duration alone does not prove a date range. Six added cases also cover unavailable dates, one night and same-day travel. Tool arguments still cannot identify who inferred each date.

## Production build diagnosis

Node 22.17.1, pnpm 10.15.1, npm registry https://registry.npmjs.org/. The manifest, lock and installed Next initially agreed on 16.4.4. The build script calls next build directly. The Next config enables Cache Components, partial prefetching and Tailwind's Turbopack CSS rule. No project security hook caused the failure.

The original build compiled, type checked and generated all four static pages before exiting 1. See evidence/before.txt for the full CLI output including the only stack line, “at ignore-listed frames”. In the installed next/dist/lib/upgrade/nudge.js, getUpgradeAssessment evaluates the security upgrade prompt. Its blocking path raises SecurityFatalError with exitCode 1 for an affected installation and available target. The prepare-upgrade code queries the npm bulk advisory endpoint. The CLI gives a generic message. It does not attribute that exception to any one CVE. Registry results in evidence/registry.txt showed these matching intervals for this release line (inclusive).

| 16.x affected interval | Advisory |
| --- | --- |
| 16.3.0–16.4.4 | [GHSA-mfr8-8qww-v76h](https://github.com/advisories/GHSA-mfr8-8qww-v76h) |
| 16.2.0–16.4.4 | [GHSA-vc7v-qv4w-wrv8](https://github.com/advisories/GHSA-vc7v-qv4w-wrv8) |
| 16.0.0–16.4.4 | [GHSA-7qx7-33qx-rqx2](https://github.com/advisories/GHSA-7qx7-33qx-rqx2), [GHSA-f3mh-rxg3-f5g2](https://github.com/advisories/GHSA-f3mh-rxg3-f5g2), [Next.js GHSA-pc58-hwjq-p385](https://github.com/vercel/next.js/security/advisories/GHSA-pc58-hwjq-p385), [GHSA-rhh4-g77r-r9qj](https://github.com/advisories/GHSA-rhh4-g77r-r9qj) |
| 16.4.0–16.4.4 | [GHSA-vvgp-ww4w-46vf](https://github.com/advisories/GHSA-vvgp-ww4w-46vf) |

With explicit approval, upgraded [next](https://registry.npmjs.org/next/16.4.5) and [eslint-config-next](https://registry.npmjs.org/eslint-config-next/16.4.5) to 16.4.5. This is the first patch above these intervals. Retained unrelated resolutions from the prior lock and used the pnpm-generated Next family resolutions and integrity values. Frozen offline installation passed. React and React DOM 19.3.0 satisfy ^19.0.0. ESLint 9.39.5 and TypeScript 5.9.3 meet the config's >=9 and >=3.3.1 requirements. See [Next.js 16 guide](https://nextjs.org/docs/app/guides/upgrading/version-16). No major migration or security bypass. The new calendar initially read wall time while prerendering. It now reads the user's local date when opened. A successful build does not establish general security.

## Phase E files

```text
frontend/package.json
frontend/pnpm-lock.yaml
frontend/src/app/globals.css
frontend/src/app/layout.tsx
frontend/src/components/FormattedOutputViewer.tsx
frontend/src/components/HeroPlanner.tsx
frontend/src/components/Navbar.tsx
frontend/src/components/ProgressModal.tsx
frontend/src/components/TripHeader.tsx
frontend/src/components/TripWorkspace.tsx
frontend/src/components/WorkspaceTabs.tsx
frontend/src/components/tabs/AttractionsTab.tsx
frontend/src/components/tabs/BudgetTab.tsx
frontend/src/components/tabs/FlightsTab.tsx
frontend/src/components/tabs/HotelsTab.tsx
frontend/src/components/tabs/ItineraryTab.tsx
frontend/src/components/tabs/MapTab.tsx
frontend/src/components/tabs/OverviewTab.tsx
frontend/src/data/mockKeralaTrip.ts
frontend/src/lib/api.ts
frontend/src/store/useTripStore.ts
frontend/src/types/trip.ts
frontend/src/components/tabs/WeatherTab.tsx
frontend/src/components/tabs/shared.tsx
frontend/tests/browser.mjs
frontend/tests/contracts.mjs
frontend/tests/server.py
docs/implementation/IMPLEMENTATION_CONTEXT.md
docs/implementation/phase_E/E01_frontend_integration_and_verification.md
```

The mockKeralaTrip file was deleted along with the client fallback generator. The original planner, navigation, workspace cards, copy/download actions and tab layout remain. Replaced invented choices and claims, static sightseeing lists and geographic illustrations with server-backed views. Flight directional filters, day selection, report text and place search remain available. Map shows destinations, route measurements when available and explicit external map links. Complete budgets can show backend percentages as bars. Removed the cheapest-pair recommendation, decorative route geometry and donut based on assumptions.

## Contracts and lifecycle

- NEXT_PUBLIC_API_URL is the API origin (default http://127.0.0.1:8000). The browser appends /api/v1. Configure the exact UI origin in WAYFARER_ORIGINS. No signing secret belongs in a public variable.
- First valid plan lazily POSTs /session. One pending promise deduplicates initialization. Check v1 token structure and matching Unix expiry seconds, then convert to milliseconds. Only the server authenticates the signature. Keep bearer state in module memory. Expiry, 401 and My Trips → End session clear references, form and active work. DELETE /session revokes remotely. Refresh loses access and the server session can remain until expiry.
- POST /trips sends origin, destination, budget or null, currency, inclusive days, adults, children, infants, summed travelers, rooms, flight preferences, trip type, dates and optional notes. A one-way trip has duration and no end_date. An ordinary JSON request gets an indeterminate native dialog with focus and cancellation. The response decoder checks trip_id, conversation_id, destination, origin, budget, currency, days, travelers, status, itinerary_markdown, latency and structured_data. Nested decoders check the consumed fields and distinguish absent, null, empty, zero and invalid values.
- Store the original trip ID separately from the conversation UUID. No incoming conversation on a fresh plan. The follow-up form sends message and conversation_id via authenticated POST /chat/stream. The JSON /chat client checks conversation_id, response, status and structured_data and is tested separately. There is no automatic replay. The stream's updated structured trip may have its own ID. It does not replace the saved resource identity.
- Incremental fatal UTF-8 decoding handles split characters, multiline data, LF/CRLF, comments and coalesced events. Check start and every JSON event's conversation and request UUID, including the response header when visible. Only task IDs and accepted statuses drive progress. Ignore unknown types after identity checks. Require one final_response and [DONE] for success. Progress is optional. Reject errors, malformed events, duplicate outcomes before DONE and interrupted streams. Always cancel and release the reader. There is no token streaming.
- AbortController identity prevents concurrent submissions and stale writes. Waiting stops after 120 seconds or user cancellation. Session creation and deletion have separate 15 and 10 second bounds. Backend reservations last until workers finish. 401/404/409/422/429/503 and transport failures use local messages. A failed update labels retained data as previous. Raw exception bodies stay out of the UI.
- Five execution statuses distinguish completion, partial data, no matches, provider failure and estimates. Generated narrative is displayed as escaped text with basic tables and lists. HTTP(S) links exclude userinfo and use noopener noreferrer. Neither the generated prose nor the links certify availability. Rates show currencies, scopes, sources, nightly/stay amounts and room assumptions. Fame is separate from ratings. Daily weather shows provenance and source dates. The UI uses server subtotals, per-stay basis and verdicts without currency conversion. Incomplete costs suppress totals and verdicts.

## Reproduction and evidence

Commands ran on Windows PowerShell. Raw files are under evidence/ in the review ZIP. The empty typefinal.txt is the successful compiler's silent stdout. No test framework installation was needed. The initial client harness had 3 failures out of 4 before implementation (client_red.txt). Its CommonJS entry points were later moved to ES modules for lint compatibility. The harness uses Node's test runner, the installed TypeScript compiler, Fetch/ReadableStream, React server rendering and Chrome DevTools over a temporary loopback port.

### Backend

Run at repository root. Each suite ran after the prerequisite and again for final verification. No xfails or unexpected failures. The first two suites emitted the existing Starlette TestClient/httpx deprecation warning. Simulated failure messages in specialist logs are expected.

```powershell
$env:UV_OFFLINE="1"
$env:PYTHON_DOTENV_DISABLED="1"
$env:PYTHONIOENCODING="utf-8"
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
uv run --no-sync pytest tests/test_api_endpoints.py -q
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
```

| Evidence pair | Exit codes | Results per run |
| --- | --- | --- |
| pre_suite / final_suite | 0 / 0 | 312 passed |
| pre_api / final_api | 0 / 0 | 5 passed |
| pre_spec2 / final_spec2 | 0 / 0 | 61 passed, 1 live test deselected |

### Frontend

The first dependency commands document the approved repair. They need no repetition on the updated checkout. Each build used a fresh shell. Only the E2E build overrides the public API URL.

```powershell
Set-Location frontend
$env:NEXT_TELEMETRY_DISABLED="1"
pnpm build # original 16.4.4, exit 1, before.txt
pnpm update next@16.4.5 eslint-config-next@16.4.5 --registry=https://registry.npmjs.org/ # exit 0
# Retain only the Next family changes in the lock
pnpm install --offline --frozen-lockfile # exit 0
pnpm exec tsc --noEmit # exit 0, typefinal.txt
pnpm lint # exit 0, lintfinal.txt
node --test tests/contracts.mjs # exit 0, unitfinal.txt, 16 passed
$env:NEXT_PUBLIC_API_URL='http://127.0.0.1:18083'
pnpm build # exit 0, e2ebuild.txt
node tests/browser.mjs # exit 0, browserfinal.txt
```

In a fresh shell from frontend, `$env:NEXT_TELEMETRY_DISABLED="1"; pnpm build` returned 0 on 16.4.5 (production.txt, four static pages). No local fixture endpoint override was set for this build. The production deployment and its remote API were not exercised.

Tests cover deduplication and epoch validation, header attachment, revocation, no-replay HTTP errors, stale completions, duplicate attempts, aborts, form boundaries, SSE framing and identities including dropped progress, malformed JSON and split UTF-8, nullable rates and ratings, multiple stays, comparable totals, historical weather and HTML/URL safety. Earlier lint attempts flagged the calendar effect and CommonJS test imports. Both issues were resolved without disabling lint rules.

### Real local journey

The harness starts production Next on 127.0.0.1:13003, headless Chrome and the repository's .venv Python running Uvicorn on 127.0.0.1:18083. It disables provider startup and injects a deterministic coordinator at the existing service factory. Authentication, authorization, CORS, admission, extraction, budget computation, event serialization and UI requests use the real application paths. A separate session received 404 on foreign trip and chat requests. A revoked session received 401. In Chrome the first form produced partial data. Tests opened all eight tabs, selected a day and report, searched places and checked the weather source date. A follow-up emitted a real task event and final response on the original thread. Cancellation followed by an independent four-day one-way plan survived the delayed worker. The test also checked no matches, a complete INR 25,600 estimate, UI revocation, provider failure, sanitized server failure and a server clock expiry.

During fixture development the complete-budget assertion failed (e2e.txt, exit 1). An empty hotel search argument and a Jaipur quote created two different coverage keys. Supplying the matching city in the synthetic search restored a comparable stay. No production budget rule changed. The final run passed. Screenshots below are linked relative to the extracted archive. Desktop used 1440 × 1050, mobile emulation 390 × 844. The test checked document width, modal focus and responsive views. External images were blocked in the browser.

- [planner](../../../evidence/planner.png)
- [mobile-planner](../../../evidence/mobile-planner.png)
- [overview](../../../evidence/overview.png)
- [budget](../../../evidence/budget.png)
- [mobile](../../../evidence/mobile.png)
- [progress](../../../evidence/progress.png)
- [complete](../../../evidence/complete.png)

## Review limits

No live LLM, travel API, booking or payment was used. Results do not establish supplier availability, narrative accuracy, security against all threats, or accessibility across screen readers and browsers. The browser journey covers Chrome emulation on Windows. The harness assumes local ports and the installed Chrome path (CHROME_PATH may override it). Authenticated data is scoped to this tab's in-memory session and the backend's single-process lifetime. Model follow-ups can return a fresh extraction with different dates or assumptions. The UI shows the returned plan without merging previous prices. Phase E remains uncommitted. No push or Phase F work.
