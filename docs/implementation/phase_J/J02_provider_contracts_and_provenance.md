# J02 provider contracts and provenance

## travel.v1

app/schemas/travel.py defines read-only identities and capabilities, geographic locations, price scope, availability, route duration, transport, experiences and outcomes. Reuses NormalizedFlightOffer and Occupancy. See api_contracts.json for Pydantic definitions and api_example.json for a synthetic structured response. These are additive projections. The existing provider adapters still return ToolResult and heterogeneous rows. They have not all migrated to typed offers.

Observations derive the provider from provider/data_source and retrieval time from the supplied timestamp or completed task. Completion is a proxy for observation time. Missing validity remains unknown. An expired or malformed expiry removes comparable flight and stay amounts during structured extraction. Cached or estimated evidence cannot establish current availability. The frontend receives up to 100 source observations, the bounded comparison and unresolved constraints. Saved results remain historical snapshots and need revalidation before use.

Operation outcomes distinguish empty, incomplete, failed and found. Quota and deadline failures use existing sanitized HTTP/SSE error paths. No model can grant a new tool capability. No change to the MCP allowlist.
