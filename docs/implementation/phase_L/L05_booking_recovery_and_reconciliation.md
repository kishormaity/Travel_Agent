# L05 booking recovery and reconciliation

## Failure boundaries

| Injected interruption | Durable observation | Recovery |
| --- | --- | --- |
| Before claim | APPROVED, no attempt | Grant remains subject to expiry |
| After claim before simulation | PREPARING | Status changes to STATUS_UNKNOWN, no resend |
| Timeout during simulation | STATUS_UNKNOWN | Remain unknown without a receipt |
| After synthetic receipt commit before local finalization | PREPARING with receipt | Reconcile the same attempt to CONFIRMED |
| After finalization before response | CONFIRMED | Read the stored result |

The fake supplier is a pure local function. Its receipt is written to a separate table in the same PostgreSQL instance. A matching digest and SIM-prefixed attempt reference are required. A loss before any receipt commit cannot be resolved from the local claim alone. Unknown attempts stay quarantined. No automatic retries or cancellation. Transitions use guarded updates and append history. FAILED is reserved for a future definitive negative outcome.

Fault injection uses exceptions at transaction boundaries. Backend process and PostgreSQL restarts were also tested separately after approval. There is no simulation of a remote supplier surviving loss of the entire database. Recovery is driven by authenticated status and reconciliation requests.
