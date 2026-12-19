# L04 concurrency and idempotency verification

## Claim sequence

Lock the session, then conversation and trip. Read the latest revision and offer after locking. Recheck the quote and action. A guarded update changes consumed_at only for an unconsumed, unexpired approval with an active owner. The attempt and PREPARING event are inserted in that transaction. PostgreSQL enforces one decision per offer, one grant per decision, one attempt per grant and one receipt per attempt.

Six simultaneous approval requests returned one success and five conflicts. Six simultaneous submissions produced one success and five conflicts. Counts verified one decision, approval, attempt and receipt in the submission case. Replays and offer replacement after claim were denied. An injected failure during event insertion rolled back the entire claim. The original unconsumed grant could then be used.

The implementation deliberately serializes work for one owner. Simulation happens after commit and outside any database transaction. Receipt persistence and finalization each use a separate short transaction. This proves local duplicate prevention in the tested scenarios. External exactly-once delivery remains unverified.
