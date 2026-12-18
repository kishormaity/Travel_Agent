# K04 booking authorization boundary

Sandbox requires an injected current-scope authenticator and a separate human-proof verifier. Tests supply both. No authentication endpoint or production identity system is connected. The service checks the trusted scope on every action and again immediately before submission.

The challenge hashes a random attempt ID and the immutable intent. This binds owner, conversation, revision, component, party digest, native offer, provider, action, reference, cancellation fee, terms, amount, currency and expiry. The service retains only a hash of the single-use random approval. Validity is bounded by five minutes, quote expiry and applicable hold deadline. Revocation, replacement, fee changes and stale evidence block dispatch. A fresh observation may advance while all material fields must stay identical. A process lock serializes claims. No generic assistant or provider output can issue a grant.

## Deferred durable design

No migration or persistent write. Before a production adapter, seek separate schema approval for immutable offer_versions (owner, component, revision, party and terms digests, encrypted references, validity), decisions (offer version, action, unique nonce hash, reauthentication evidence, expiry, revocation and consumption), attempts (unique decision, provider idempotency key, payload hash, state and version) and reconciliation_events (unique provider event ID, verified outcome and timestamp). Enforce one active component intent and consume the decision with attempt creation in one locked transaction. Define retention and recovery before rollout. In-memory locks and fresh random tokens cannot prevent new duplicate orders across processes or after crashes.
