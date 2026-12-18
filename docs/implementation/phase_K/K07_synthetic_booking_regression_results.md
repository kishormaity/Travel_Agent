# K07 synthetic booking regression results

## Offline results

| Check | Passed |
| --- | ---: |
| K1 synthetic booking | 65 |
| Core and regression including Phase J | 357 |
| Supplemental J contract | 1 |
| Specialist | 61 |
| LLM offline | 33 |
| Frontend contracts | 19 |
| Total | 536 |

No failures in the final runs. One live specialist case deselected. The historical evaluation matched the accepted J JSON including 31/34 end-to-end successes. All 30 Phase J scenarios are included in core. The isolated regression runner copied the source and fixtures into a temporary directory to protect previous generated results. Its first configuration disabled the async plugin and split a quoted specialist filter. Corrected and reran without application changes. Starlette TestClient warning remains.

K1 tests exercise ordered legs, local offsets, room and price coverage, capability and scope checks, approval and grant replay, malicious checkout destinations, a simulated eight-way claim race, revocation, hold expiry, changed fees, lost response, forged confirmation and status reconciliation. The test fixture blocks external socket, model and MCP operations. No external transaction observed.

TypeScript and ESLint completed with exit 0. React server rendering verified the unavailable notice. The archive includes the raw logs and offline runner. Booking command uses python -m pytest tests/regression/test_booking_k1.py -v --tb=short. Frontend commands use node --test tests/contracts.mjs, local tsc --noEmit and local eslint from frontend.

NOT RUN due to absent isolated PostgreSQL infrastructure and no downloads in this offline phase: 30 database-dependent core tests skipped, 5 API and 12 persistence tests omitted, second database version and browser restart flow omitted. Production Next build NOT RUN because layout uses Google font loading and this phase permits no new external requests. No live provider probes. Historical database passes remain historical.
