# L10 reservation management

## What changed

Open My Trips, choose View sandbox reservations beside a saved trip, then select Sandbox history in its itinerary. The newest 20 synthetic offers appear first. Older offers uses a version cursor. Each entry opens its review details, approval, simulated payment applicability, reservation state, ordered events, and attempt identity when a claim exists. Return to itinerary closes the panel in the associated saved workspace. Historical revision numbers identify the original scope. The workspace opens the current saved itinerary, without restoring a superseded quote.

GET /api/v1/trips/{trip_id}/sandbox/history accepts an optional before cursor. GET /api/v1/trips/{trip_id}/sandbox/history/{offer_id} includes the event timeline. At most one attempt exists per offer. These reads never consume grants, alter pending outcomes or return a usable approval ID. A list is scoped to one owned saved trip. There is no standalone customer account or global order lookup.

The existing POST on the sandbox path accepts hotel (default for L1 compatibility) or flight. The server chooses the native ID and terms. A hotel example uses the saved party size. A separate flight example uses fictional airports, dates and simulated adults. Neither represents a quote from trip search. Transport is explicitly unavailable.

No migration. l001 stores one demo component namespace. Within it, server-issued DEMO-INN- and DEMO-AIR- identities separate products. Version numbers advance across the whole trip under the existing owner and conversation locks. Each product checks only its latest version. Historical hotel digests and the single-use approval constraint remain intact. This bounded model supports one claimed attempt per family per trip. A future multi-segment order system needs distinct durable component identifiers.
