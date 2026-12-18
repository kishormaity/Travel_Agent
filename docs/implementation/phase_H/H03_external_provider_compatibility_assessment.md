# H03 | Existing provider compatibility

## Evidence and scope

Source of execution priority is app/agents/flight/agent.py and app/tools/{hotels,places}.py. The manager's historical "sole" OctoTrip and OBO comments and the permissions comment about OBO conflict with those paths. Discovery order in app/mcp/remote/manager.py does not set priority. Endpoints and credentials below correspond to app/core/config.py. Tool names are checked against app/mcp/remote/permissions.py after prefixing and alias resolution. Discovery never confers permission. No booking, prebooking, payment, modification or cancellation is allowed, even with confirmation.

This review used public documentation and synthetic fixtures only. **For each of the eight integrations, prior live availability, exact current schema, quotas and production egress remain unverified in this acceptance record.** H14 exercised Groq planning only. A historical integration test name or sample payload does not establish current service. Check terms, data retention, attribution, commercial display and cloud IP permission for each before activation. No provider has an assumed SLA or unlimited free use. Unless indicated below no numeric plan quota was established. Confirm account limits and 429 behavior individually. Prices and search results may vary by region, date and account.

| Provider and execution | Public contract and configuration | Offline evidence and remaining checks |
|---|---|---|
| [Fli](https://github.com/punitarani/fli) primary | FLI_MCP_URL on loopback port 8001. Bundled Google Flights client, no API key. Flight/date searches and airport lookup. | Fixtures cover direction, class, stop filters, party fields, outage and normalization. Local child uses 8 s timeout setting. Bundled throttling and internal retries can outlast the caller. Verify international routes, currency, taxes, per-person versus party total and both legs. Check Google access terms and cloud IP blocking separately from MIT code rights. |
| [OctoTrip](https://octotrip.app/) fallback | OCTOTRIP_MCP_URL on mcp.octotrip.app. Advertises free keyless flight and rental car search. Only flight search enabled here. | Fli unavailable or failed leads here, successful empty Fli results retain their meaning. Two retries after first attempt. Verify outbound/return scope, child and infant treatment, fare units, route coverage and public-use limits. No automatic assumption that fare covers everyone. |
| [HasData](https://hasdata.com/mcp/google-hotels) dated hotel primary | HASDATA_MCP_URL and HAS_DATA_API_KEY or HASDATA_API_KEY. API key header, docs also describe OAuth. Google Hotels by query, dates, adults and currency. | Geocode first. Dated searches with key use INR. Normalization and fallback tested. Confirm the advertised google_travel_hotels schema matches an authorized getGoogleHotels name. Verify international city identity, taxes, entire stay and room count. Requested rooms alone cannot prove offer coverage. Check credit cost per query. |
| [Geoapify Places](https://apidocs.geoapify.com/docs/places) fallback | GEOAPIFY_API_KEY for global place discovery, geocoding and routing. GEOAPIFY_API_BASE_URL and GEOAPIFY_ROUTING_API_BASE_URL. | Synthetic geocoder, caching and category mapping. Also a prerequisite for noncanonical hotel locations, so disabling it can prevent primary searches. POIs give no verified room availability or stay price. Check local language, boundary, [credits](https://www.geoapify.com/pricing/), attribution and allowed server use. |
| [Apify](https://docs.apify.com/integrations/claude-desktop) attractions primary | APIFY_MCP_URL selects actor details and [HappiTap](https://apify.com/happitap/city-tourism-attractions-finder). APIFY_TOKEN or APIFY_API_TOKEN or APIFY_API_KEY. Bearer token. Community actor advertises global sights from USD 10 per thousand results. | Fixtures exercise parsing, no-token fallback and access control. Verify qualified city and returned country, run latency, actor limits, dataset authorization and charges. Starting the actor can create paid work and retained data even for informational searches. No ticket, room or fare quotes inferred. |
| [OBO](https://onebookingonline.com/mcp/) configured only | OBO_MCP_URL, optional OBO_API_KEY in X-OBO-Key. Advertises keyless hotel searches, offers and policies. | Read allowlist only. Verify coverage, occupancy, full-stay totals, taxes and anonymous limits before any separately authorized use. No automatic fallback. |
| [MAQAMI](https://maqami.co/mcp/) configured only | MAQAMI_MCP_URL, optional MAQAMI_MCP_API_KEY. Public search advertised without a key. Hotel, flight and checkout features exceed local permissions. | Only selected hotel and location reads. Mutation names denied. Confirm endpoint, auth, region inventory, price basis and room scope. No local passenger search via this server. |
| [TicketLens](https://www.ticketlens.com/en/ai) configured only | TICKETLENS_MCP_URL and optional TICKETLENS_MCP_API_KEY. Experience, tour and POI reads. | Permission surface reviewed. Verify credentials, city coverage, per-ticket taxes and attribution before use. No accommodation or flight totals. |

The MCP discovery cap is eight seconds per server in parallel. Remote invocation defaults to ten seconds via REMOTE_MCP_TIMEOUT with transport settings capped at twenty. REST place and geocoder calls use ten seconds, routing twenty. Apify polling and dataset fetches share the remaining graph budget. A remote job can continue after timeout. Measure cloud p95 and test cold starts. Disable incompatible providers by name pending separate review. Never extend deadlines or promote an alternate automatically.

## Future travel validation proposal only

Require separate permission for each service and a cost ceiling first. Run a single isolated adapter at a time. At most four MCP tools/list operations (Fli, OctoTrip, HasData, Apify) and one tools/call per listed server plus one Geoapify request, nine application operations total. Transport handshakes are additional. No automatic retry, fallback, polling or dataset download. Skip actors or scrapers if upstream work cannot be bounded within approval. Stop on schema drift, missing entitlement or throttling. No OBO, MAQAMI or TicketLens traffic. Proposed arguments follow.

~~~json
{
  "fli_search_flights":{"origin":"DEL","destination":"BLR","departure_date":"2027-03-01","cabin_class":"ECONOMY","max_stops":"ANY","passengers":2,"children":0,"infants_in_seat":0,"currency":"INR"},
  "flight_octotrip_search":{"origin":"DEL","destination":"BLR","departure_date":"2027-03-01","adults":2,"children":0,"infants":0,"trip_class":"Y","currency":"INR"},
  "hasdata_google_travel_hotels_getGoogleHotels":{"q":"Kochi, Japan","checkInDate":"2027-03-01","checkOutDate":"2027-03-05","adults":2,"currency":"INR"},
  "apify_happitap_city_tourism_attractions_finder":{"searchMode":"CITY_NAME","cityName":"Paris, France","categories":["tourist attractions"],"maxResultsPerCategory":1,"language":"en"},
  "Geoapify GET /v2/places":{"categories":"accommodation.hotel","filter":"circle:2.3522,48.8566,1000","limit":1}
}
~~~

Expect matching route/date and explicit scope or an unknown price basis, Kochi in Japan for four nights with unverified room coverage flagged, Paris-only sights or pending run, and one or zero nearby unpriced hotel POIs. Empty results and provider failures must remain distinct. HasData and Geoapify consume account credits. One Apify result has an indicative starting cost of USD 0.01 before any other fees or minimums. Confirm actual plan costs first. No guaranteed zero-cost run.

## Groq engineering review

[Structured outputs](https://console.groq.com/docs/structured-outputs) distinguishes JSON object mode, best effort and strict schemas. [GPT-OSS 120B](https://console.groq.com/docs/model/openai/gpt-oss-120b) and [20B](https://console.groq.com/docs/model/openai/gpt-oss-20b) support strict outputs. Qwen qwen/qwen3.8-27b is listed for best effort. Keep JSON object mode where configured, bounded history and output, Pydantic, argument checks, DAG checks and semantic constraints. Schema validity cannot ensure country, route, price provenance or passenger correctness. Effective H configuration uses 120B, 20B, Qwen. Source defaults without environment overrides use Qwen, 120B, 20B. Neither order changed.

Original evals/results/live_h.json is immutable. Delhi return and currency passed. Kochi omitted Japan in the proposal. Paris hit 429. Three reported calls used 6420 input and 1344 output tokens. Fourth usage unknown. All original authorization consumed.

Propose two additional isolated planner invocations of openai/gpt-oss-120b, one per input below. Enforce 12000 input tokens per attempt including prompt, 4096 output per attempt, 24000 input and 8192 output total. Use a verified tokenizer or conservative upper bound before sending. No retries, fallback, replanning, provider execution or persistence. Stop on 429. Record raw qualifier fidelity separately from repaired arguments, validation and usage.

1. Find hotels in Kochi, Japan for two adults from 2027-03-01 to 2027-03-05.
2. Find hotels and attractions in Paris, France from 2027-03-01 to 2027-03-05.

Require valid DAGs, correct dates and explicit occupancy where supplied. Every location including generated tasks must retain the right country. Paris needs both tools. Abstention is safe but earns no success. Do not overwrite H14.
