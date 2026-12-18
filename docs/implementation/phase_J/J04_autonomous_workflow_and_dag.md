# J04 autonomous workflow and dag

## Planner decisions and dependencies

The registered six travel tools, local reasoning, Groq order, coordinator, validation and scheduler remain. Flights use Fli then OctoTrip, hotels use dated HasData then Geoapify, attractions use Apify then Geoapify. OBO, MAQAMI and TicketLens remain configured with existing authorization.

app/services/scope.py recognizes bounded English component requests. The planner filters independent out-of-scope proposals and rejects conflicting dependent plans. Explicit flight, hotel and currency queries no longer automatically insert sightseeing. Broad or ambiguous plan language retains older planning behavior. Intent extraction is heuristic. It cannot infer arbitrary negation or complex user priorities.

For complete form requests with a nonempty proposal, add missing single-city flights when the date and airport mapping are available. Add dated stays per city and road legs between consecutive cities. Hotel research waits for independent flight and relevant sight tasks without introducing a reverse dependency. Ready reads still use LangGraph Send. Compiled fixture verifies both parents execute concurrently before the hotel join. Failed parents may block dependents under existing scheduler semantics.

Trip extraction performs the deterministic post-search join. It groups activities and ranks returned properties. The current query remains city-based, without dynamic hotel re-query by cluster. Multi-city flight selection still requires validated proposal coverage. Unsupported airports, missing dates and unsupported markets need clarification. No background autonomous booking work.
