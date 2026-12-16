# Wayfarer AI v2 — Implementation Context

- **Original Baseline:** `main` at `774ce693caee94ca599356b606b1d48ef281450a`
- **Active Branch:** `feature/wayfarer-v2-reliability`
- **Completed Phases:**
  - **Phase A:** Regression harness (`tests/regression/`, 14 tests) + offline network blocker.
  - **Phase B** — [B11 verification](phase_B/B11_codex_core_correctness_verification.md) supersedes B09/B10 for execution semantics. ISSUE-02/07/13/14/15 cover failure handling, dependency preservation, shared replan accounting, request-scoped updates and schema-based reuse. Offline core verification passed with 137 passed and four strict future-phase xfails. Separate API verification had two passes and the unseeded trip-demo 404. Phase C added same-conversation admission control.
  - **Phase C** — [C01 verification](phase_C/C01_session_security_and_api_verification.md). The local A/B checkpoint is `dfb5cf63e4167d0e5f2f519caafa858e2259e833`. Signed anonymous sessions own bounded conversation memory and trips. One lifespan service handles all graph entry points and rejects overlapping conversation work. MCP uses canonical read-only authorization. Core 212 passed and 2 Phase D xfailed. API 5 passed. Single-process backend verification only.
- **Pending Phases:**
  - **Phase D:** International hotel `", India"` fix & room math (`ISSUE-04`), currency short-circuit (`ISSUE-09`).
  - **Phase E:** Frontend `next@16.4.4` upgrade (`ISSUE-05`), bearer session lifecycle and POST SSE consumption. Read C01 for the backend contract.
