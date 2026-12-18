# L08 regression and restart evidence

## Final counts

| Unique test group | Pass |
| --- | ---: |
| Core and regression including K1 | 452 |
| API | 5 |
| Persistence including L1 | 41 |
| Specialist offline | 61 |
| Offline LLM | 33 |
| Supplemental J contract | 1 |
| Frontend Node contracts | 19 |
| Total | 612 |

The evidence inventory uses pytest classname and parametrized name plus distinct Node test names. The J baseline accounts for 517 identities. K1 added 65 booking tests and one frontend test, with 47 database-dependent identities previously deferred. This reconciles 517 + 66 - 47 = 536. L1 restored those 47 and added 29, yielding 612. The earlier focused J cases, K1 subset, preliminary runs and 498 PostgreSQL 18 repeats add no unique tests. See identities.json. One live OctoTrip case excluded. No final failures or xfails. The existing Starlette TestClient deprecation warning remains.

PostgreSQL 17.12 and 18.7 each passed 452 core, 5 API and 41 persistence tests. A real pg_ctl restart after approval required a changed postmaster start time and a successful claim. The test fixture now disposes its setup pool before yielding because the first restart left a stale teardown connection. Four initial fault assertions expected 500. The middleware maps injected TimeoutError to 504. Corrected those assertions and reran both persistence suites. The database restart case requires WF_DISPOSABLE_PG pointing to the approved disposable cluster root and validates the path, port and live data directory before restarting. Never point these tests at shared infrastructure.

The historical evaluation reran in a temporary copy and matched the full J JSON, including 31/34 end-to-end successes. The supplemental contract capture also ran in that copy. Prior evidence was preserved. TypeScript, ESLint, Next production build with loopback API URL and Chrome integration passed. Empty lint and type-check files indicate successful silent exits. Browser checks and build gates are separate from the 612 identities.

Final raw test output, JUnit records, sanitized restart log extracts, browser screenshots, evaluation metrics, identity lists and verification scripts are included in the review archive. No live travel or model request was made.
