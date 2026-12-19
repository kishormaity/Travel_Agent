# L06 authentication and ownership

## Access controls and retention

The signed anonymous session remains the identity boundary. The API never accepts owner, conversation, terms, prices, references or traveler details as write inputs. A foreign trip is unavailable, a stale grant or offer conflicts, and a revoked or expired bearer is rejected. Booking data stays out of planner memory, trip snapshots, SSE, prompts and application logging. Responses inherit the no-store policy. No customer document or financial input fields exist.

Immutable records preserve a minimal owner and trip scope independently of ordinary cascades and revision pruning. The retention test deletes the trip and sweeps the session, then checks the receipt and offer. Once ownership cannot be re-established the application cannot retrieve those records. The first release intentionally lacks a customer recovery mechanism or admin bypass.

Before real reservations, decide stronger customer identity and recovery separately. Require reauthentication, revocation across devices, retention and deletion rules, encrypted supplier references, access audits, lifecycle management and operational reconciliation. An anonymous bearer in one tab can be lost or stolen. A holder can simulate decisions. No new authentication service was introduced.
