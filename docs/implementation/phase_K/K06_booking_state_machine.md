# K06 booking state machine

Each record represents one action for one component. A subsequent action creates a new record with its own approval. The previous result remains separate. The service serializes simulated calls in process.

| From | Permitted outcome |
| --- | --- |
| DRAFT | AWAITING_APPROVAL or EXPIRED |
| AWAITING_APPROVAL | APPROVED, REJECTED or EXPIRED |
| APPROVED | PREPARING after one verified claim, REJECTED or EXPIRED |
| PREPARING | HELD for preparation, BOOKING_CREATED for creation, AWAITING_PAYMENT for checkout, definitive FAILED or STATUS_UNKNOWN |
| HELD | New creation approval subject to hold expiry |
| BOOKING_CREATED | Status reconciliation or new checkout decision |
| AWAITING_PAYMENT | Remain pending, verified CONFIRMED, EXPIRED, FAILED or STATUS_UNKNOWN |
| CONFIRMED | Separate cancellation intent with exact reference and fee |
| STATUS_UNKNOWN | Status only, restricted to the action's valid results, verified failure or expiry |
| REJECTED, EXPIRED, FAILED, CANCELLED | Terminal for this attempt |

Confirmation requires an authoritative status result with matching attempt, provider, native ID, party, reference where known, exact terms and issuance evidence. Cancellation requires separate status verification. A timeout, redirect, malformed receipt, contradictory state or unsolicited confirmation isolates the attempt in STATUS_UNKNOWN. No blind resend. The offline demonstration retains only the latest active record per component in its map. Terminal recovery, replacement after rejection, durable cancellation tracking and refund settlement are deferred.
