# L11 partial booking and reconciliation

## Component outcomes

| Synthetic case | Verified behavior |
| --- | --- |
| Successful flight and declined hotel | Matching flight receipt stays visible. Only the hotel fails. |
| Successful hotel without transport | Hotel remains confirmed in the sandbox. Unsupported transport commands are refused. |
| Expiry after claim before dispatch | Synthetic expiry refusal recorded. No supplier simulation runs. |
| Dispatch outstanding | History shows PREPARING without mutating the claim. |
| Missing, mismatched or malformed evidence | Remains STATUS_UNKNOWN. Reconciliation cannot manufacture success. |
| Late matching evidence | The original attempt can be reconciled after restart. No duplicate send. |

The simulation commits an immutable receipt separately. A terminal result requires both the exact offer digest and a recognized reference bound to that attempt ID. Synthetic refusal and pre-dispatch expiry have distinct markers. Unknown outcomes remain quarantined. An L1 status request still conservatively moves unfinished claims to unknown. History reads alone do not. A conflicting immutable receipt requires review. Malformed evidence cannot be overwritten by a browser request.

The user can draft a component-specific request for alternatives. This action fills the existing chat input and sends nothing. Review the wording and choose Send separately. No offer, reference, financial terms or approval identifier enters the draft. The planner has no transactional capability. A suggested itinerary change cannot undo a confirmed simulation.

## Cancellation boundary

Deferred. l001 permits CREATE decisions only, one decision per offer, and no cancellation or refund state. Reusing a creation grant would violate the authorization boundary. A later separately approved design must bind a new decision to the exact reservation, affected components, terms, fee, currency and expiry. Keep request, verified cancellation and refund settlement separate. No actual refund is promised.

## Future evidence

A real adapter would require approved authoritative status access, authenticated supplier identity and verified order-to-attempt correlation. Validate owner, native offer, scope, dates, quantities, final charges, currency and issuance independently. Use authenticated status reads or signed events with timestamp checks, replay prevention, idempotency and retained audit. Model partial fulfillment, payment and issuance separately. An HTTP success, browser return or payment receipt cannot prove ticket issuance. Never retry an uncertain mutation on a guess.
