# A04 — Existing Test Baseline

- **Offline Unit Suite (`test_dag_validation.py`, `test_scheduler.py`, `test_resilience.py`, `test_response_formatting.py`, `test_state_reconciliation.py`):** `33 passed, 4 failed` (`0.47s`).
- **API Suite (`test_api_endpoints.py`):** `2 passed, 1 failed` (`10.90s`, `test_get_trip_default` -> HTTP 404).
- **Frontend:** `npx tsc --noEmit` passed (`0`); `pnpm build` failed (`1`, `SecurityFatalError` on `next@16.4.4`).
