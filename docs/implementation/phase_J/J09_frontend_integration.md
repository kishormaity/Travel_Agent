# J09 frontend integration

## Existing trip view

The optional planning and observations fields keep earlier saved trips readable. The itinerary card shows schedule status, constraints, stay dates and alternatives by city, source, quote freshness, circuit minutes when known, missing evidence and potential lodging savings. Day cards use the existing ordered activity and transit presentation. Source details expand to show observation and expiry metadata. Budget shows excluded deposits and optional costs separately. No payment or booking interface.

The browser fixture for the complete trip now supplies synthetic party, fee, validity and capacity evidence plus unequal 20 and 30 minute legs. The browser checks the 50 minute circuit along with the existing restore, streaming and partial-budget assertions. See evidence/wayfarer_J_*.png in the review ZIP. These are synthetic local sessions. The generated narrative and raw result tabs remain separate from deterministic recommendations. Historic saved snapshots can become stale.
