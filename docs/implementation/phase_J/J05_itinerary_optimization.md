# J05 itinerary optimization

## Deterministic bounded search

WAYFARER_MAX_CITIES, WAYFARER_MAX_SIGHTS and WAYFARER_MAX_STAYS default to 3, 6 and 3 and clamp to those upper bounds. Additional candidates and unresolved locations are flagged. Dates split by integer boundaries into contiguous nights. The default split is a planning assumption when the form provides only overall dates. Stamp each daily block in destination-local civil time.

Prioritize dated visits, then priority-one activities. Seed clusters using geographic proximity. Prefer directed route times where available. Apply a bounded reversal pass across at most 15 pairs when slots and priorities permit. Recompute directed path cost and retain only improvements. Validate the resulting order against time windows. One alternate ordering by slot or closing time is accepted only if it recovers more visits. This is a local heuristic. No proof of optimality.

The optimizer supports opens, closes, duration_minutes, visit_date, slot, accessible and ticket_available fixture fields. Missing timing yields provisional activities. Unavailable items and failed slots are surfaced in issues. Existing place providers rarely supply these fields. No additional ticket inventory was queried. General natural-language scheduling, date-specific holiday calendars and arbitrary venue opening intervals remain future work.
