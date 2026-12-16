# Wayfarer AI v2 — Implementation Context

- **Original Baseline:** `main` at `774ce693caee94ca599356b606b1d48ef281450a`
- **Active Branch:** `feature/wayfarer-v2-reliability`
- **Completed Phases:**
  - **Phase A:** Regression harness (`tests/regression/`, 14 tests) + offline network blocker.
  - **Phase B** — [B11 verification](phase_B/B11_codex_core_correctness_verification.md) supersedes B09/B10 for execution semantics. ISSUE-02/07/13/14/15 cover failure handling, dependency preservation, shared replan accounting, request-scoped updates and schema-based reuse. Offline core verification passed with 137 passed and four strict future-phase xfails. Separate API verification had two passes and the unseeded trip-demo 404. Concurrent same-thread checkpoint ordering remains unverified.
- **Pending Phases:**
  - **Phase C:** Session isolation (`ISSUE-01`) and same-thread concurrency control, SSE `call_soon_threadsafe` (`ISSUE-03`), `CreateTripRequest` bounds (`ISSUE-08`), CORS/error sanitization (`ISSUE-10`).
  - **Phase D:** International hotel `", India"` fix & room math (`ISSUE-04`), currency short-circuit (`ISSUE-09`).
  - **Phase E:** Frontend `next@16.4.4` upgrade (`ISSUE-05`).
