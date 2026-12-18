# K02 provider independent booking contracts

app/schemas/booking.py defines immutable strict snapshots. The existing travel.v1 responses permit estimates and omissions. They cannot authorize a booking. A trusted adapter would need to obtain separate complete native evidence.

Adapter exposes capability discovery, lookup, a cancellation quote, single action submission and status reconciliation. Access defaults to UNSUPPORTED. Lookup, status and cancellation quotes must be strictly read-only. Preparation, creation, checkout and cancellation are state-changing. A stateful fare check cannot implement lookup.

app/services/booking_sandbox.py accepts only the synthetic sandbox identity. Dependency injection is internal to tests. No provider registry, HTTP endpoint, MCP permission, real adapter or planner tool was added. Provider identity checks supplement isolation. They cannot authenticate an arbitrary Python plugin. The synthetic adapter lives in tests only.

Fli then OctoTrip, HasData then Geoapify, Apify then Geoapify and all OBO, MAQAMI, TicketLens, Groq and persistence settings are unchanged.
