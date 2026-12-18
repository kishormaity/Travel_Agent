# L14 final feature regression

## Baseline verification

Branch feature/wayfarer-v2-reliability, HEAD d19276c. Original archives were preserved separately. CRC checks, manifest hashes, patch boundaries and byte comparison passed for 284 combined files before editing. The J, K1 and L1 patches apply in sequence over the H checkpoint with the earlier I context. Their respective boundaries cover 49, 15 and 22 files. Index empty.

| Archive | Payloads | SHA-256 |
| --- | ---: | --- |
| J | 290 | 0d1ba6e7f8e134a57e9de9c059ba1ef4115697d005d72aa33fafa0c97974b73b |
| K1 | 28 | 125e487bbdccb42634546615d9bd59a7eedd922914f31ab41ede6594d5134575 |
| L1 | 69 | 24e792976fd47b32bc9fa74b23dded0c99196c5e1bd10650e6a3d3e09a153b92 |

## Final identity reconciliation

| Suite | Passed |
| --- | ---: |
| Core and regression | 452 |
| API | 5 |
| Persistence | 61 |
| Specialist | 61 |
| Offline LLM | 33 |
| Supplemental contract | 1 |
| Node contracts | 21 |
| Unique total | 634 |

Compared pytest class and parametrized test name plus Node test names against the archived L1 identity list. All 612 prior identities present, 20 new PostgreSQL tests and two new frontend tests. The earlier 59-case persistence run and the PostgreSQL 18.7 repeat of 518 tests add no distinct identities. Zero final failures. One live OctoTrip test deliberately excluded. Starlette TestClient deprecation warning remains.

PostgreSQL 17.12 and 18.7 each exercised the core, API and persistence suites with isolated schemas. Tests restarted the postmaster after approval and separately with an unresolved flight and an approved hotel. A changed start time and a valid post-restart claim were required. The workflow blocked duplicate dispatch and preserved the unresolved flight on reconciliation without evidence. Backend restart tests separately validated receipt recovery. The server-side harness blocks network and model calls. Negative tests cover foreign owners and trips, injected fields and operations, duplicate decisions, changed revisions, old grants, mismatched receipts, missing evidence and preparation expiry.

The historical evaluation reran on a temporary copy and matched the complete J JSON, including 31/34 end-to-end. TypeScript, ESLint, Next production build using the loopback API URL and Chrome integration passed. Browser output and screenshots are separate evidence. Silent lint and type-check logs indicate successful exits. The validation scripts, raw logs, JUnit identities, selected PostgreSQL startup and shutdown lines and screenshot files are under evidence in the review ZIP.
