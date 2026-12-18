# L15 consolidated capability inventory

## Classification

These labels describe the strongest evidence available for the specified scope. Historical live observations are restricted to the operations actually tested. No current supplier inventory, service availability or production entitlement was verified in L2.

| Capability | Classification | Boundary and evidence |
| --- | --- | --- |
| Trip form, validation, qualification, date and party constraints | IMPLEMENTED_AND_VERIFIED_OFFLINE | D, J and regression suite |
| Coordinator, LangGraph planning, DAG validation, parallel execution, retries and bounded repair | IMPLEMENTED_AND_VERIFIED_OFFLINE | Core tests with controlled inputs |
| Groq model selection, fallback and structured validation | IMPLEMENTED_AND_VERIFIED_OFFLINE | G and H offline tests, same configuration |
| Individual historical Groq planner calls | LIVE_VERIFIED | G01 and H03 limited evidence, including unsuccessful H attempts. No L2 live calls |
| Flight normalization, routing and ranking | IMPLEMENTED_AND_VERIFIED_OFFLINE | Fli then OctoTrip conditional fallback. No live fare guarantee |
| Accommodation extraction and pricing | IMPLEMENTED_AND_VERIFIED_OFFLINE | HasData then Geoapify. Room, occupancy and night checks |
| Attraction search routing | IMPLEMENTED_AND_VERIFIED_OFFLINE | Apify then Geoapify. Configured OBO, MAQAMI and TicketLens read boundaries preserved |
| Maps, geocoding, routing, weather and currency | IMPLEMENTED_AND_VERIFIED_OFFLINE | Controlled service responses and provenance. Live coverage unverified |
| Directed itinerary optimization, stay comparison and budget handling | IMPLEMENTED_AND_VERIFIED_OFFLINE | Bounded heuristics with partial and estimated outcomes |
| SSE, follow-up, history, session revocation and saved revisions | IMPLEMENTED_AND_VERIFIED_OFFLINE | Local Chrome and actual PostgreSQL recovery |
| Health, deadlines, quotas, capability restrictions and regression evaluation | IMPLEMENTED_AND_VERIFIED_OFFLINE | Local operational controls. Process quotas cannot guarantee billing |
| Provider-independent matching, state machine, checkout destination checks | SYNTHETIC_ONLY | K1 fixtures, no real destinations |
| Single-use decisions, atomic attempt claims, audit and crash recovery | SYNTHETIC_ONLY | Real PostgreSQL, simulated effects only |
| Reservation history, independent flight and hotel outcomes, payment display, reconciliation and replanning drafts | SYNTHETIC_ONLY | L10–L14. No external purchase, ticket or payment |
| Proposed supplier checkout, external status verification and refund tracking | DOCUMENTED_ONLY | I11, I12 and L11 |
| FareEagle, MAQAMI, TicketLens and OctoTrip rental expansion | BLOCKED | J3 received HTTP 403 on initialization. Attribution unknown. No retries |
| Real holds, reservation creation, checkout, payment, issuance, cancellation and refunds | BLOCKED | No authorized transactional adapter, terms, verification or strong identity |
| Durable cancellation demo and transport simulation | DEFERRED | CREATE-only approval model and no supported transport offer |
| Permanent customer identity, secure recovery, retention governance and audited support | DEFERRED | L12. Requires separate design and approval |
| Production deployment, hosted validation, capacity and operational readiness | DEFERRED | Local evidence only |

## Real-world prerequisites

Obtain contractual authorization, commercial terms, cost controls, verified inventory and exact native offer matching. Require trusted customer identity, recoverable ownership, explicit action-specific consent, protected data handling, independently verified hosted checkout, provider-side duplicate controls, authenticated status and issuance evidence, reconciliation of ambiguous outcomes, cancellation and refund processes, retention and incident response. Require separate review before enabling any new external capability.
