# D01 — Travel data correctness and verification

## Decision

PASS for the offline backend scope on feature/wayfarer-v2-reliability. Phase D is pending independent review. The Phase C checkpoint dc4e66af0e2e89cd1dd1609730168d9fdc7b0f33 follows dfb5cf63e4167d0e5f2f519caafa858e2259e833. Before committing, all 75 non-evidence files matched the accepted Phase C archive by SHA-256. The accepted delta applied against the index and reversed against the working tree. The user approved the 24-file list in evidence/checkpoint.txt. The staged patch hash was unchanged at commit. The D delta starts at that commit. No push or Phase D commit.

The final runs passed 355 tests with no failures, errors or xfails. One opt-in live OctoTrip test was deselected. Only the offline fallback and outage cases were selected from the Fli integration module. Server startup, discovery and live shopping require a network or running service and were excluded. No provider or LLM traffic was sent. Both FastAPI runs reported the Starlette TestClient httpx deprecation warning. Dependency changes are outside scope.

## Findings and behavior

- ISSUE-04. The hotel wrapper hardcoded India, the geocoder preferred Indian matches and the normalizer assigned every property to India. Canonical domestic matches including Goa and Jaipur are retained. Geoapify candidates for other cities must have matching names, coordinates and compatible country and state metadata. A missing or ambiguous match fails before MCP dispatch. Qualified Kochi in Japan stays in Japan. Synthetic Paris, London and Tokyo queries resolve to France, United Kingdom and Japan. The fallback reuses the resolved coordinates with a 50 km hotel discovery radius. Provider coverage, local spellings and border proximity can still limit results. A candidate set cannot prove global uniqueness. There is no separate executable AccommodationAgent class in this checkout. The registered tool and its HasData normalizer implement that path.
- The old floor division recommended two rooms for five adults and overwrote recommendations with requests. Occupancy validates 1–9 adults and positive room requests. The local two-adults-per-room heuristic yields 1, 1, 2, 2, 3, 3, 4, 4, 5. An explicit four-room request for five adults keeps recommended_rooms 3 and requested_rooms and effective_rooms 4. Children and infants remain in the party count, without assumed hotel capacity. occupancy_confirmed is false. HasData receives q, checkInDate, checkOutDate, adults and currency through the existing authorized MCP name. Only adults is an occupancy filter. Geoapify applies none.
- ISSUE-09. A positive finite amount and both supported codes are validated before identity conversion. INR 1,000 returns INR 1,000 at 1.0 with no HTTP call, no provider and no rate date. Unsupported codes, zero, negatives, NaN and infinity are rejected. The static Frankfurter currency subset is conservative. The synthetic daily reference converted USD 25 to INR 2,000 at 80 on 2026-01-02. The response must echo the source amount and base. Rate type, provider and date distinguish reference data from identity. No live trading claim.
- ISSUE-21/22. Previously a missing Fli price became zero, currency could be filled from configuration and each separate leg was marked round trip. Fli's bundled serializer uses the outbound price for a complete return itinerary. OctoTrip total_price or price is the quote for the supplied itinerary. An inbound segment distinguishes combined itineraries. Neither adapter establishes passenger coverage reliably. Both leave fare_scope unknown. Fli date quotes also carry direction coverage, source and nullable currency. Calendar quotes are excluded from itinerary costing. No assumed adult-only schedule is substituted for a mixed party.
- Ranking preserves the 55% price, 30% duration and 0.15 per-stop score. It removes duplicate normalized offers, preserves input order on ties and uses a round-trip total once. No price rankings for mixed comparisons, no missing or nonpositive amounts in cheapest, no missing durations in fastest. With a missing leg the other remains usable. Both clean empty legs succeed. Failure without a usable leg fails. Separate legs remain sequential. An explicit nested provider error is handled as failure.
- The local airport registry distinguishes UDI from UDR. Exact codes and parenthesized codes survive normalization. Udaipur maps to UDR, London (LGW) retains LGW, Goa maps to GOI while uppercase GOA denotes Genoa. Airport prefixes are no longer inferred from arbitrary names. The historical ocean and unsupported-mode checks remain. A synthetic 20 metre road route between Kochi and Munnar passed the old upper-only guard. Nonfinite, negative or grossly short distances are now rejected with a 5% and 1 km allowance for coordinate differences.
- Attraction defaults previously used 5.0, classification stars and hardcoded review scores. Provider rating, scale and review count are nullable. Fame remains a separate sort signal. Static Bengaluru suggestions identify their source. The CLI and response summary preserve missing ratings. Generated prose remains unverified and must never be parsed as provider records.
- WeatherAPI current readings require an actual timestamp and temperature. Open-Meteo daily rows are joined by date. Past dates use same-date historical data. Beyond 16 days the most recent earlier matching calendar date provides a seasonal example, without precipitation probability. With the clock fixed at 2026-01-01 the fixture for 2027-03-02 used 2025-03-02. A missing 2027-03-01 row stayed unavailable. These single-day examples are not statistical climate normals. No Jaipur coordinates or synthetic pleasant weather are substituted.

## Money and independent controls

The old calculator defaulted to a return journey, multiplied fares by travelers and substituted accommodation estimates. Category calculations now use Decimal and round once per category to 0.01 with ROUND_HALF_UP. Totals sum the rounded compatible categories. This application convention also applies to currencies with other customary minor units. The first eligible quote per required direction or stay is a planning choice. Alternative offers are never added together. No automatic FX, multi-stay optimizer or inference of taxes. HasData ratePerNight and totalRate remain separate, with original details and available taxes. A missing or unparseable quote leaves live_rates_available false. HasData room scope remains unknown unless explicitly established upstream. A per-room multiplication based on a recommended count or assumed nights is an estimate.

| Control | Before | Final expected and asserted |
|---|---|---|
| A, 5,000 × 2 one way | 20,000 | 10,000 INR |
| B, combined group | 72,000 | 18,000 INR |
| C, two separate legs | already passed | (5,200 + 4,900) × 2 = 20,200 INR |
| D, 3,800 nightly, two actual nights, one room | 15,200 | 7,600 INR |
| E, total for all three rooms | already passed on this fixture | 7,600 INR once |
| F, missing outbound or return | no trip_type parameter | 10,400 INR partial, verdict null |
| G, USD fare and INR stay | 34,400 mixed | null total, INR subtotal 34,000 |
| Three rooms at 3,800 for two nights | 15,200 | 22,800 INR |
| Group quote 10.005 | 40 | 10.01 INR |

For the five-day two-person combined example the asserted categories are flights 20,200, accommodation 7,600, transport 7,400, meals 11,000, visits 4,000 and miscellaneous 4,000 INR. The estimated total is 54,200 against a requested 90,000, leaving 35,800. Local INR assumptions are 2,400 plus 1,000/day for transport, 1,100/person/day for food, 500/person/touring day and 1,000 plus 300/person/day for miscellaneous. Estimates have no measured accuracy guarantee.

## Phase E contract

- Keep Phase C authentication, ownership, POST streaming and admission controls. Trips accept optional positive integer rooms. Validated form fields take precedence over generated notes. Free-text parsing remains heuristic, including defaults of two adults and seven days if omitted.
- Trip, chat, final SSE and structured status use complete, partial, no_matches, provider_failure or estimated. Complete describes successful execution with results. Partial includes an incomplete requested return or mixed useful and unavailable results. Clean empty searches give no_matches. No usable result with a failed task gives provider_failure. Narrative alone gives estimated. Failed tasks and failed envelopes do not contribute provider rows. Treat narrative_source generated and day provenance estimated as suggestions. Display structured values independently of generated Markdown.
- Show direction, round_trip_requested, journey_scope (one_way, round_trip, unknown), fare_scope (group, per_passenger, unknown), price_source, currency and nullable price or total_round_trip_price. A quoted amount can be displayed with unknown coverage but cannot establish a group total. Hide absent links and rankings. Show separate nightly and total stay amounts, room_scope (per_room, all_rooms, unknown), occupancy guidance and applied filters. Never infer booking confirmation.
- Render absent ratings, reviews, rating_scale, weather measures and money as unavailable. Use daily date, source_date and data_type (forecast, historical, seasonal_estimate or unavailable). Current observations have observation_time and realtime_observation. A mixed daily series may contain several types.
- Show user_budget separately from known_subtotal and estimated_total. Each category has amount, currency, provenance, basis, notes and source. Exclude foreign units from the subtotal. With incomplete coverage suppress percentages, total and surplus claims. A null is_within_budget means unknown. Real quotes with unknown scope will commonly yield partial budgets. Provider behavior was not verified live.

## File inventory

### Production
- app/agents/accommodation/normalizer.py
- app/agents/flight/agent.py
- app/agents/flight/normalizer.py
- app/agents/response_agent.py
- app/api/v1/endpoints/chat.py
- app/api/v1/endpoints/trips.py
- app/prompts/planner_prompt.py
- app/prompts/response_prompt.py
- app/schemas/flight.py
- app/schemas/pricing.py
- app/services/currency_service.py
- app/services/geocoding_service.py
- app/services/maps_service.py
- app/services/places_service.py
- app/services/request_normalizer.py
- app/services/trip_extractor.py
- app/services/weather_service.py
- app/tools/currency.py
- app/tools/flights.py
- app/tools/hotels.py
- app/tools/places.py
- app/tools/weather.py
- fli/mcp/server.py

### Tests
- tests/conftest.py (modified)
- tests/regression/test_budget_calculation.py (new)
- tests/regression/test_flight_price_semantics.py (new)
- tests/regression/test_flight_ranking.py (new)
- tests/regression/test_hotel_location_and_occupancy.py (new)
- tests/regression/test_structured_trip_status.py (new)
- tests/regression/test_travel_data_correctness.py (modified)
- tests/regression/test_weather_provenance.py (new)
- tests/test_api_endpoints.py (modified)
- tests/test_fli_integration.py (modified)
- tests/test_flight_ccu_blr_oneway.py (modified)
- tests/test_flight_quality_reliability.py (modified)
- tests/test_geographic_and_hotel_hardening.py (modified)
- tests/test_rajasthan_reliability.py (modified)
- tests/test_tools.py (modified)

The earlier sum test now checks the compatible subtotal and null total. ISSUE-04 and ISSUE-09 passed with --runxfail before removal of their markers. The historical fixtures supply explicit currency, preserve UDI and Phase B exact-input reuse, use the renamed flight_options summary, and mock the current weather dispatch path. The first historical run hit the HTTP transport blocker twice because the old tests mocked an unused method. Neither call left the process. The guard stayed active. Offline Fli and CCU fixtures replace startup and remote execution. The raw errors in passing runs include intentionally simulated failures.

## Run record

The review ZIP contains the complete raw streams under evidence/ using the filenames below. Each run used UV_OFFLINE=1, PYTHON_DOTENV_DISABLED=1 and PYTHONIOENCODING=utf-8 with the existing installed environment. Intermediate runs used the source and test inventory at that step. The last three commands are the final non-overlapping selection.

```text
red.txt (exit 1)
uv run --no-sync pytest tests/regression/test_budget_calculation.py tests/regression/test_hotel_location_and_occupancy.py tests/regression/test_flight_ranking.py tests/regression/test_structured_trip_status.py tests/regression/test_weather_provenance.py tests/regression/test_travel_data_correctness.py -q --tb=short --runxfail
51 failed, 5 passed in 4.27s

target.txt (exit 0)
uv run --no-sync pytest tests/regression/test_budget_calculation.py tests/regression/test_hotel_location_and_occupancy.py tests/regression/test_flight_ranking.py tests/regression/test_structured_trip_status.py tests/regression/test_weather_provenance.py tests/regression/test_travel_data_correctness.py -q --tb=short --runxfail
56 passed in 4.01s

history.txt (exit 1)
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py -k 'not live_octotrip_integration' -q --tb=short
9 failed, 49 passed, 1 deselected, 2 errors in 7.12s

core1.txt (exit 0)
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
267 passed, 1 warning in 6.50s

api1.txt (exit 0)
uv run --no-sync pytest tests/test_api_endpoints.py -q
5 passed, 1 warning in 1.21s

spec2.txt (exit 0)
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
61 passed, 1 deselected in 8.94s

more_red.txt (exit 1)
uv run --no-sync pytest tests/regression/test_flight_price_semantics.py -q --tb=short
8 failed, 5 passed in 4.87s

more_green.txt (exit 1)
uv run --no-sync pytest tests/regression/test_flight_price_semantics.py -q --tb=short
1 failed, 12 passed in 1.77s

extended.txt (exit 1)
uv run --no-sync pytest tests/regression/test_flight_price_semantics.py tests/regression/test_structured_trip_status.py tests/regression/test_budget_calculation.py tests/regression/test_weather_provenance.py -q --tb=short
3 failed, 40 passed in 3.28s

core.txt (exit 0)
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
286 passed, 1 warning in 7.75s

api.txt (exit 0)
uv run --no-sync pytest tests/test_api_endpoints.py -q
5 passed, 1 warning in 1.30s

specialists.txt (exit 0)
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
61 passed, 1 deselected in 8.79s

form_red.txt (exit 1)
uv run --no-sync pytest tests/regression/test_hotel_location_and_occupancy.py tests/regression/test_flight_price_semantics.py -q --tb=short
2 failed, 38 passed in 3.94s

final.txt (exit 0)
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
289 passed, 1 warning in 7.62s

final_api.txt (exit 0)
uv run --no-sync pytest tests/test_api_endpoints.py -q
5 passed, 1 warning in 1.18s

final_specialists.txt (exit 0)
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
61 passed, 1 deselected in 8.85s
```

## Final correctness gate — accommodation and flight coverage

PASS. This section supersedes the earlier single-stay policy and test counts. Only `app/services/trip_extractor.py` changed in production during this gate. The first compatible hotel previously ended the entire accommodation calculation. Flight selection also lost distinct routes under one direction key.

The failing Jaipur–Udaipur fixture returned INR 7,600 for accommodation and INR 44,000 overall. The corrected five-day fixture counts Jaipur on March 1–3, 2027 at INR 7,600 and Udaipur on March 3–5 at INR 8,000. Accommodation is INR 15,600. Adding INR 10,000 for two one-way passengers and INR 26,400 in local estimates gives **INR 52,000**. The verdict is true against INR 90,000 only with coverage established. A missing Udaipur quote leaves INR 44,000 as a partial subtotal with null estimated_total and is_within_budget.

- The first compatible quote per case-insensitive city and check-in/check-out window is retained. The accommodation category exposes stays with dates, currency, scope, basis, amount and provenance. For multiple windows or destinations, completeness requires dated, contiguous coverage spanning the trip, aligned with supplied travel dates, and coverage of all supplied destination and search keys. Destination names signal potential gaps and never allocate nights. Overlapping alternatives are excluded from the sum. Missing, unpriced, undated or mixed-unit coverage suppresses a complete verdict. A lone undated total can contribute to the subtotal. No FX or itinerary optimization is attempted.
- Failed, empty and partial searches remain coverage signals. Distinct routes, dates or leg identifiers within one direction prevent a complete total. Two separate reverse searches can establish a return when the routes and dates match. Unresolved multi-leg searches preserve only the supported pricing subset. The policy can conservatively flag day trips, aliases and flexible-date alternatives. It cannot detect requirements absent from both input and plan.
- Added 17 cases in `tests/regression/test_budget_calculation.py`, covering same-window alternatives, single-city totals, nightly and stay rates, date boundaries, missing and overlapping stays, currencies, repeated cities, separate routes, reverse legs and failed tasks. Historical assertions remain intact.

The final three D01 commands passed **372 tests** with zero failures and zero xfails. The focused 29 tests are included in core. The same live exclusion and TestClient warning apply. Raw streams are in evidence/ with the following file names and exit codes.

```text
gate_red.txt (exit 1)
uv run --no-sync pytest tests/regression/test_budget_calculation.py -q --tb=short
12 failed, 13 passed in 2.03s

gate_first.txt (exit 0)
uv run --no-sync pytest tests/regression/test_budget_calculation.py -q --tb=short
25 passed in 0.96s

gate_edges.txt (exit 1)
uv run --no-sync pytest tests/regression/test_budget_calculation.py -q --tb=short
2 failed, 27 passed in 1.39s

gate_budget.txt (exit 0)
uv run --no-sync pytest tests/regression/test_budget_calculation.py -q --tb=short
29 passed in 0.86s

gate_core.txt (exit 0)
uv run --no-sync pytest tests/test_dag_validation.py tests/test_scheduler.py tests/test_resilience.py tests/test_response_formatting.py tests/test_state_reconciliation.py tests/regression/ -q -rxX
306 passed, 1 warning in 7.89s

gate_api.txt (exit 0)
uv run --no-sync pytest tests/test_api_endpoints.py -q
5 passed, 1 warning in 2.95s

gate_specialists.txt (exit 0)
uv run --no-sync pytest tests/test_geographic_and_hotel_hardening.py tests/test_hasdata_accommodation.py tests/test_flight_quality_reliability.py tests/test_flight_data_integrity.py tests/test_rajasthan_reliability.py tests/test_tools.py tests/test_flight_ccu_blr_oneway.py tests/test_fli_integration.py::test_provider_fallback_when_fli_offline tests/test_fli_integration.py::test_both_flight_providers_unavailable -k 'not live_octotrip_integration' -q --tb=short
61 passed, 1 deselected in 10.14s
```

## Phase E prerequisite — single stay

The original single-window branch skipped period validation. With Jaipur March 1–3 against March 1–5, 2027, it returned INR 44,000 as complete. The fix in app/services/trip_extractor.py preserves INR 7,600 and reports a partial INR 44,000 subtotal with null estimated_total and is_within_budget. For a single stay, dated hotel search arguments take precedence as the explicit required window. Otherwise a known overnight travel range requires matching quote dates. A duration alone does not prove required nights. The backend cannot distinguish planner-inferred hotel dates from user-supplied dates inside the same tool arguments.

Six additional test_budget_calculation.py cases exercise partial, missing, exact, shorter explicit, one-night and same-day windows. The budget module initially had 2 failures and 33 passes. The three D01 commands then returned exit 0 with 312 core, 5 API and 61 specialist passes, one live deselection and zero xfails.
