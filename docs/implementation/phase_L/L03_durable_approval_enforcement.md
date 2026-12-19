# L03 durable approval enforcement

## Decision scope

The existing visitor dependency authenticates a dedicated POST. The database rechecks session ownership, expiry, revocation, conversation and current saved revision under locks. Only a fictional CREATE action is supported. The client supplies the reviewed offer UUID. Owner, conversation, version, provider identity, party digest, terms and prices are server-derived. The offer digest includes action, expiry, scope, terms, native identity and version. K1 strict room, capacity and whole-stay price validation applies.

A unique immutable decision records approval or refusal. An affirmative decision issues one opaque grant with the earlier of the offer expiry or five minutes from approval. The grant ID is visible only on the owner's approved view and has no authority without a valid session. The ten-minute synthetic quote uses a fixed fictional product and the saved traveler count, modeled as adults. Any changed current revision or regenerated quote prevents use of stale terms. A replacement version requires a fresh decision. Expiry is derived on inspection. Supersession records an expiry event for a non-rejected offer.

No chat, provider tool, generic prompt or model output can call this workflow through the graph. The API demonstrates explicit consent with the current bearer. It does not establish independent human presence or reauthentication.
