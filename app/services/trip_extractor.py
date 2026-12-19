import re
from app.schemas.pricing import Occupancy
from datetime import datetime, timedelta
from typing import Any
from app.schemas.planner.execution_plan import ExecutionPlan

DEFAULT_BENGALURU_ATTRACTIONS: list[dict[str, Any]] = [
    {"name": "Bugle Rock Park", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Historic natural rock formation featuring landscaped gardens, ancient geological significance, and peaceful walking pathways."},
    {"name": "Ashoka Pillar Monument", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Iconic heritage pillar monument situated in Jayanagar, symbolizing Ashoka's lion capital with cultural open squares."},
    {"name": "Lalbagh Botanical Garden", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "World-renowned botanical gardens spanning 240 acres with a historic Victorian glass house and centuries-old trees."},
    {"name": "Sri Chamarajendra Park", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Popularly known as Cubbon Park, a 300-acre lush green retreat with colonial buildings, statues, and shady bamboo groves."},
    {"name": "Kempegowda Tower, Bengaluru", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "One of four 16th-century watchtowers built by Bengaluru's founder, offering panoramic vantage points over the city."},
    {"name": "Jawaharlal Nehru Planetarium", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Premier science and astronomy attraction featuring full-dome sky theater shows and interactive science exhibits."},
    {"name": "Floral Clock", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Celebrated seven-meter ornamental clock mechanism adorned with dynamic seasonal floral arrangements at Lalbagh."},
    {"name": "Lotus Pond - Lalbagh", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Picturesque lotus and water lily pond creating a serene natural sanctuary for migratory birds and landscape photography."},
    {"name": "Jaya Prakash Narayana Park", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Sprawling 85-acre urban green space in Mathikere featuring musical fountains, four lakes, and manicured jogging paths."},
    {"name": "Bengaluru Palace", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Tudor-revival royal palace built by Chamaraja Wadiyar with fortified arches, stained glass, and vintage royal memorabilia."},
    {"name": "Banyan Tree HSR", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Towering heritage banyan tree providing an expansive shaded canopy and a quiet nature stop in southeastern Bengaluru."},
    {"name": "Snow City Bengaluru", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Indoor sub-zero snow theme park with ice slides, snow play zones, and winter sports entertainment."},
    {"name": "Bengaluru Fort", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "16th-century stone fortification originally built by Kempe Gowda I and fortified by Hyder Ali, showcasing carved stone arches."},
    {"name": "Tipu Sultan's Summer Palace", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Magnificent two-storey teakwood palace adorned with carved pillars, floral motifs, and a historical gallery of the Anglo-Mysore wars."},
    {"name": "Begur Fort", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "Ancient circular mud fort dating back to the Western Ganga dynasty with historical Panchalingeshwara temple inscriptions."},
    {"name": "Namma Bengaluru Aquarium", "city": "Bengaluru", "rating": None, "data_source": "static", "category": "Tourist Attractions", "description": "The second largest aquarium in India, exhibiting diverse indigenous and exotic freshwater aquatic species in Cubbon Park."},
]


def extract_structured_trip_data(
    user_goal: str,
    final_response: str,
    execution_plan: ExecutionPlan | None = None,
    trip_id: str = "trip-demo",
    form=None,
    qualified_destinations=(),
) -> dict[str, Any]:
    """
    Parses execution plan tasks and final response into a structured trip payload
    consumed by the Wayfarer SPA dashboard. Dynamically adapts to user destination,
    duration, travelers count, and budget.
    """
    flights: list[dict[str, Any]] = []
    hotels: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    weather: list[dict[str, Any]] = []
    attractions: list[dict[str, Any]] = []

    from datetime import timezone
    from app.schemas.travel import evidence
    from app.services.scope import scope
    from app.services.trip_planning import build, reconcile
    intent = scope(user_goal)
    planning = None
    observed = []
    outcomes = []
    # Keep the requested searches even when no usable provider rows survive.
    searches = {"search_hotels": [], "search_flights": []}
    incomplete = set()
    targets = {"search_flights": flights, "search_hotels": hotels, "get_current_weather": weather,
               "search_places": attractions, "get_route": routes, "get_directions": routes}
    for task in execution_plan.tasks.values() if execution_plan else ():
        if task.tool_name == "llm_reasoning":
            continue
        if task.tool_name in searches:
            searches[task.tool_name].append(getattr(task, "arguments", {}) or {})
        result = task.result
        envelope = result.model_dump() if hasattr(result, "model_dump") else result
        if (task.status != "completed" or task.error or envelope is None
                or isinstance(envelope, dict) and (envelope.get("error") or envelope.get("success") is False)):
            incomplete.add(task.tool_name)
            outcomes.append("failure")
            continue
        meta = (envelope.get("metadata") or {}) if isinstance(envelope, dict) else {}
        rows = envelope.get("data", envelope) if isinstance(envelope, dict) else envelope
        if isinstance(rows, dict):
            for key in ("flights", "hotels", "verified_properties", "places"):
                if key in rows:
                    rows = rows[key]
                    break
        records = rows if isinstance(rows, list) else [rows]
        records = [r.model_dump() if hasattr(r, "model_dump") else r for r in records]
        records = [dict(r) for r in records if isinstance(r, dict) and r and not r.get("error")
                   and r.get("success") is not False and r.get("status") != "no_route_found"]
        for row in records:
            proof = evidence(row,getattr(task,"finished_at",None))
            freshness = proof.freshness(datetime.now(timezone.utc))
            observed.append(dict(tool=task.tool_name,source=proof.source.name,
                                 retrieved_at=proof.retrieved_at.isoformat() if proof.retrieved_at else None,
                                 expires_at=proof.expires_at.isoformat() if proof.expires_at else None,
                                 freshness=freshness))
            if task.tool_name in ("search_hotels","search_flights") and (proof.retrieved_at or row.get("expires_at")):
                row["freshness"] = freshness
                if freshness=="expired" or proof.missing:
                    row.update(price_source="unavailable",price=None,total_price=None,
                               price_per_night=None,total_round_trip_price=None)
        if task.tool_name == "search_flights":
            records = [r for r in records if r.get("route_match") is not False]
            if (form.max_stops == "NON_STOP" if form else re.search(r"\b(non[- ]?stop|direct)\b", user_goal, re.I)):
                records = [r for r in records if r.get("stops") == 0 and r.get("is_direct", True)]
        if not records or meta.get("status") == "PARTIAL":
            incomplete.add(task.tool_name)
        if task.tool_name in targets:
            targets[task.tool_name].extend(records)
        if task.tool_name == "get_current_weather" and records and records[0].get("data_type") == "unavailable":
            outcomes.append("empty")
            continue
        outcomes.append("partial" if meta.get("status") == "PARTIAL" else ("ok" if records else "empty"))

    # 2. Extract metadata from user_goal and final_response
    # Duration days
    days_match = re.search(r"(\d+)\s*[- ]day", user_goal, re.IGNORECASE)
    duration_days = min(31, max(1, int(days_match.group(1)[:3]))) if days_match else 7

    # Origin
    origin = "your origin"
    origin_match = re.search(r"(?:\bfrom|Departure Origin:|Origin:)\s+([A-Za-z0-9\s\(\)]+?)(?:\s+to|\s+from|\s+dated|,|\.|\n|$)", user_goal, re.IGNORECASE)
    origin_match = re.search(r"Departure Origin: ([^\n]+)", user_goal) or origin_match
    if origin_match:
        origin = origin_match.group(1).strip()

    # Destination parsing - flexible and dynamic
    destinations: list[str] = []

    # Case 0: Structured "Target Destination: <City>"
    dest_struct = re.search(r"(?:Target Destination:|Destination:)\s+([A-Za-z0-9\s,&]+?)(?:\s*\(|\n|,|\.|$)", user_goal, re.IGNORECASE)
    if dest_struct:
        raw_dest = dest_struct.group(1).strip()
        parts = [p.strip() for p in re.split(r"[,&]+|\band\b", raw_dest) if p.strip() and len(p.strip()) > 1]
        if parts:
            destinations = parts

    # Case A: "to <City1>, <City2> and <City3>"
    if not destinations:
        to_match = re.search(r"to\s+([A-Za-z\s,&]+?)(?:\s+(?:from|between|with|for|\d)|\.|$|\s+dated)", user_goal, re.IGNORECASE)
        if to_match:
            raw_to = to_match.group(1).strip()
            parts = [p.strip() for p in re.split(r"[,&]+|\band\b", raw_to) if p.strip() and len(p.strip()) > 1]
            if parts:
                destinations = parts

    # Case B: "Plan a X-day <Destination> trip"
    if not destinations:
        goal_dest_match = re.search(r"Plan a \d+[- ]day\s+([A-Za-z0-9\s,&]+?)\s+trip", user_goal, re.IGNORECASE)
        if goal_dest_match:
            raw_dest = goal_dest_match.group(1).strip()
            parts = [p.strip() for p in re.split(r"[,&]+|\band\b", raw_dest) if p.strip()]
            if parts:
                destinations = parts

    # Case C: Known regions
    if not destinations:
        for d in [
            "Kochi", "Munnar", "Alleppey", "Thekkady", "Wayanad", "Varkala",
            "Jaipur", "Udaipur", "Jodhpur", "Jaisalmer", "Goa", "Delhi", "Mumbai",
            "Bangalore", "Manali", "Shimla", "Agra", "Varanasi", "Rishikesh",
            "Ooty", "Kashmir", "Srinagar", "Ladakh", "Leh"
        ]:
            if re.search(rf"\b{d}\b", user_goal, re.IGNORECASE):
                if d not in destinations:
                    destinations.append(d)

    if not form:
        from app.services.requirements import qualify_chat
        destinations = qualify_chat(user_goal, [], qualified_destinations) or destinations
    if not destinations:
        destinations = ["Custom Destination"]

    # Travelers count
    travelers_match = re.search(r"(\d+)\s*(adult|traveller|traveler|person|people)", user_goal, re.IGNORECASE)
    def count(label):
        match = re.search(r"(\d{1,2})\s*" + label, user_goal, re.I)
        return int(match[1]) if match else 0

    adults = int(travelers_match[1][:2]) if travelers_match else 2
    rooms = count("room") or next((h.get("requested_rooms") for h in hotels if h.get("requested_rooms")), None)
    group = Occupancy(adults=adults if 1 <= adults <= 9 else 2, requested_rooms=rooms,
                      children=count("child"), infants=count("infant"))
    travelers = group.adults + group.children + group.infants
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", user_goal)
    start_date = dates[0] if dates else "Day 1"
    end_date = dates[1] if len(dates) > 1 else f"Day {duration_days}"
    budget_match = re.search(r"budget\s*(?:of|:)?\s*(?:([a-z]{3})|₹|rs\.?)?\s*(\d[\d,]*(?:\.\d+)?)", user_goal, re.I)
    currency_match = re.search(r"Total Budget: ([A-Z]{3})", user_goal)
    currency = currency_match[1] if currency_match else ((budget_match[1] if budget_match else None) or "INR").upper()
    user_budget = float(budget_match[2].replace(",", "")) if budget_match and len(budget_match[2]) < 20 else None

    # Validated request fields take precedence over prose and optional notes.
    if form is not None:
        duration_days = form.days
        origin = form.origin
        from app.services.requirements import cities_for
        destinations = cities_for(form.destination) or [form.destination]
        start_date = str(form.start_date or "Day 1")
        end_date = str(form.end_date or f"Day {duration_days}")
        currency, user_budget = form.currency, form.budget
        group = Occupancy(adults=form.adults, requested_rooms=form.rooms, children=form.children, infants=form.infants)
        travelers = form.travelers

    # Extract sections from final_response
    sections: dict[str, str] = {}
    current_sec = "Overview"
    lines = final_response.split("\n")
    cur_lines = []

    for line in lines:
        stripped = line.strip()
        potential_heading = None
        for h in [
            "Overview", "Trip Overview",
            "Itinerary", "Day-wise Itinerary",
            "Flights", "Flight Details",
            "Hotels", "Accommodation Options",
            "Budget", "Estimated Budget",
            "Recommendations", "Important Information"
        ]:
            if stripped.lower() in [h.lower(), f"{h.lower()}:", f"### {h.lower()}", f"## {h.lower()}"]:
                potential_heading = h
                break

        if potential_heading:
            if cur_lines:
                sections[current_sec] = "\n".join(cur_lines).strip()
                cur_lines = []
            current_sec = potential_heading
        else:
            cur_lines.append(line)

    if cur_lines:
        sections[current_sec] = "\n".join(cur_lines).strip()

    overview_text = sections.get("Overview") or sections.get("Trip Overview") or (
        f"A customized {duration_days}-day journey exploring {', '.join(destinations)} designed for {travelers} travelers. "
    )

    # Clean standardized section map for direct frontend tab rendering
    canonical_sections = {
        "overview": sections.get("Overview") or sections.get("Trip Overview") or overview_text,
        "itinerary": sections.get("Itinerary") or sections.get("Day-wise Itinerary") or "",
        "flights": sections.get("Flights") or sections.get("Flight Details") or "",
        "hotels": sections.get("Hotels") or sections.get("Accommodation Options") or "",
        "budget": sections.get("Budget") or sections.get("Estimated Budget") or "",
        "recommendations": sections.get("Recommendations") or "",
    }

    # Ensure attractions exist for destination (fallback to Bengaluru defaults if needed)
    if not execution_plan and not attractions and any("bengaluru" in d.lower() or "bangalore" in d.lower() or "blr" in d.lower() for d in destinations):
        attractions = [dict(a) for a in DEFAULT_BENGALURU_ATTRACTIONS]

    # 3. Dynamic Day-wise Itinerary
    itinerary_days = _parse_itinerary_days(
        sections.get("Itinerary") or sections.get("Day-wise Itinerary") or "",
        destinations,
        start_date,
        duration_days,
        origin,
        weather=weather,
        attractions=attractions,
    )

    outbound_flights = [f for f in flights if f.get("direction") != "return"]
    return_flights = [f for f in flights if f.get("direction") == "return"]
    bundled = any(f.get("journey_scope") == "round_trip" for f in flights)
    roundtrip = bool(return_flights or bundled or re.search(r"round[- ]?trip|return flight", user_goal, re.I)
                     or any(f.get("round_trip_requested") for f in flights))
    if form is not None:
        roundtrip = form.trip_type == "roundtrip"
    trip_type = "roundtrip" if roundtrip else "oneway"
    if roundtrip and flights and not bundled and not (outbound_flights and return_flights):
        outcomes.append("partial")
    if not outcomes:
        status = "estimated"
    elif "partial" in outcomes or len(set(outcomes)) > 1 and "ok" in outcomes:
        status = "partial"
    elif "failure" in outcomes:
        status = "provider_failure"
    else:
        status = "complete" if "ok" in outcomes else "no_matches"
    if form and not form.start_date:
        incomplete.update(("search_flights","search_hotels"))
    if form and len(destinations)>1:
        covered = {str(row.get("city","")).casefold() for row in hotels + attractions + weather}
        if status=="complete" and any(city.casefold() not in covered for city in destinations):
            status = "partial"
    pricing_hotels = hotels
    if execution_plan and intent=="complete":
        planning,pricing_hotels = build(user_goal,destinations,start_date,duration_days,group,currency,
                                        user_budget,hotels,attractions,routes,flights)
        if not flights:
            planning["issues"].append("Flight schedule unavailable")
        if incomplete:
            planning["issues"].append("Incomplete provider results")
    budget_data = _calculate_budget_breakdown("", user_budget, flights, pricing_hotels, travelers,
                                              duration_days, destinations, trip_type, currency, group,
                                              hotel_requests=() if form and len(destinations)==1 else searches["search_hotels"],
                                              flight_requests=searches["search_flights"],
                                              incomplete=incomplete, trip_start=start_date,
                                              trip_end=(str(form.start_date + timedelta(days=form.days-1))
                                                        if form and form.start_date else end_date))
    for day in itinerary_days:
        day["provenance"] = "estimated"
    if not roundtrip and duration_days > 1:
        last = itinerary_days[-1]
        last.update(title="Rest and departure planning", transit=None, activities=last["activities"][:2])
    if planning is not None:
        old_weather = {d["day"]: d.get("weather") for d in itinerary_days}
        itinerary_days = planning.pop("days")
        for day in itinerary_days:
            day["weather"] = old_weather.get(day["day"])
        reconcile(planning,budget_data,flights,routes,user_goal,pricing_hotels,attractions)
    elif intent in ("search_flights","search_hotels","convert_currency","get_route","get_current_weather"):
        itinerary_days = []
    for key, records in (("flights", flights), ("hotels", hotels)):
        canonical_sections[key] = "\n".join(
            f"- {r.get('airline') or r.get('name') or key} · {r.get('price_source', 'unavailable')} "
            f"({r.get('fare_scope') or r.get('room_scope') or 'unknown'} coverage)" for r in records)
    canonical_sections["budget"] = "\n".join(
        f"- {c['name']} · {c['provenance']} " +
        (f"{c['amount']} {c['currency']}" if c["amount"] is not None else "")
        for c in budget_data["categories"])

    clean_title = f"{duration_days}-Day {', '.join(destinations[:3])} Journey"

    return {
        "trip_id": trip_id,
        "title": clean_title,
        "destination_summary": ", ".join(destinations),
        "destinations": destinations,
        "travel_dates": {
            "start": start_date,
            "end": end_date,
            "duration_days": duration_days,
            "formatted": f"{start_date} – {end_date} ({duration_days} Days)",
        },
        "travelers": {
            "count": travelers,
            "label": f"{travelers} travelers",
        },
        "status": status, "occupancy": group.details(), "narrative_source": "generated",
        "overview": overview_text,
        "itinerary": itinerary_days,
        "trip_type": trip_type,
        "flights": flights,
        "outbound_flights": outbound_flights,
        "return_flights": return_flights,
        "hotels": hotels,
        "routes": routes,
        "weather": weather,
        "attractions": attractions,
        "budget": budget_data, "planning": planning, "observations": observed[:100],
        "operation_outcomes": [{"ok":"found","failure":"failed","partial":"incomplete","empty":"empty"}[s]
                               for s in outcomes],
        "raw_sections": canonical_sections,
        "final_response": final_response,
    }


def _parse_itinerary_days(
    itinerary_text: str,
    destinations: list[str],
    start_date_str: str,
    duration_days: int = 7,
    origin: str = "Delhi",
    weather: list[dict[str, Any]] = None,
    attractions: list[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """
    Generates day-by-day structured itinerary items covering ALL famous attractions
    discovered across Days 1 to (N-1), leaving Day N strictly reserved as a Rest Day
    with zero sightseeing.
    """
    origin_clean = origin.split("(")[0].strip() if origin else "Delhi"
    valid_atts = [p for p in (attractions or []) if p.get("name")]
    num_atts = len(valid_atts)

    def _format_day_date(day_num: int) -> str:
        try:
            base_d = datetime.strptime(str(start_date_str).strip()[:10], "%Y-%m-%d").date()
            target_d = base_d + timedelta(days=day_num - 1)
            return target_d.strftime("%a, %b %d")
        except Exception:
            try:
                base_d = datetime.strptime(str(start_date_str).strip()[:11], "%d %b %Y").date()
                target_d = base_d + timedelta(days=day_num - 1)
                return target_d.strftime("%a, %b %d")
            except Exception:
                return f"Day {day_num}"

    def _find_day_weather(day_num: int) -> dict[str, Any] | None:
        if not weather:
            return None
        target_date_str = None
        try:
            base_d = datetime.strptime(str(start_date_str).strip()[:10], "%Y-%m-%d").date()
            target_date_str = (base_d + timedelta(days=day_num - 1)).strftime("%Y-%m-%d")
        except Exception:
            pass

        for w in weather:
            daily = w.get("daily_forecast") or []
            for df in daily:
                if target_date_str and df.get("date") == target_date_str:
                    return {
                        **df,
                        "condition": df.get("condition"),
                        "recommendation": df.get("recommendation"),
                    }
        return None

    # Number of touring days (all days except the final return date)
    tour_days = max(1, duration_days - 1) if duration_days > 1 else 1

    # Distribute all attractions evenly across the touring days (Days 1 to tour_days)
    chunks: list[list[dict[str, Any]]] = [[] for _ in range(tour_days)]
    if num_atts > 0:
        for idx, att in enumerate(valid_atts):
            chunk_idx = idx % tour_days if num_atts <= tour_days else min(idx * tour_days // num_atts, tour_days - 1)
            chunks[chunk_idx].append(att)

    days: list[dict[str, Any]] = []

    for day_num in range(1, tour_days + 1):
        city = destinations[(day_num - 1) % len(destinations)]
        prev_city = destinations[(day_num - 2) % len(destinations)] if day_num > 1 else None
        has_transit = prev_city and prev_city != city
        day_atts = chunks[day_num - 1]

        # Compose activities featuring the assigned attractions
        activities = []
        if day_num == 1:
            activities.append({
                "time": "Morning",
                "title": f"Arrival from {origin_clean} & Hotel Check-in",
                "description": f"Allow time to arrive from {origin_clean} and arrange a transfer to your accommodation in {city}.",
                "tag": "Arrival & Check-in",
            })
            if len(day_atts) >= 1:
                a1 = day_atts[0]
                activities.append({
                    "time": "Afternoon",
                    "title": f"Explore {a1['name']}",
                    "description": a1.get("description") or f"Visit {a1['name']}. Discover the celebrated sights, architecture, and scenic surroundings in {city}.",
                    "tag": a1.get("category") or "Sightseeing",
                })
            else:
                activities.append({
                    "time": "Afternoon",
                    "title": f"Explore {city} Cultural Environs",
                    "description": f"Afternoon stroll through {city}'s vibrant central district and artisan markets.",
                    "tag": "Culture & Sights",
                })

            if len(day_atts) >= 2:
                a2 = day_atts[1]
                activities.append({
                    "time": "Evening",
                    "title": f"Visit {a2['name']} & Welcome Dinner",
                    "description": a2.get("description") or f"Evening tour of {a2['name']} followed by authentic regional dinner at a top-rated dining restaurant.",
                    "tag": "Culture & Dining",
                })
            else:
                activities.append({
                    "time": "Evening",
                    "title": f"Sunset Leisure & Welcome Dinner in {city}",
                    "description": f"Twilight promenade followed by a welcome dinner featuring traditional delicacies.",
                    "tag": "Sunset & Dining",
                })

            att_names = [a["name"] for a in day_atts]
            day_title = f"{city}: Arrival & {att_names[0]}" if att_names else f"{city}: Arrival & Orientation"
            day_summary = (
                f"Welcome to {city}. Smooth transfer from {origin_clean}, check-in, and immersive visits to "
                f"{', '.join(att_names) if att_names else 'historic city landmarks'}."
            )
        else:
            if len(day_atts) == 0:
                activities.append({
                    "time": "Morning",
                    "title": f"{city} Heritage & Architecture Tour",
                    "description": f"Guided morning walk covering signature cultural points of interest across {city}.",
                    "tag": "Heritage Tour",
                })
                activities.append({
                    "time": "Afternoon",
                    "title": "Local Bazaars & Regional Dining",
                    "description": f"Enjoy traditional lunch followed by an artisan craft walk through local trading markets.",
                    "tag": "Culinary & Crafts",
                })
                activities.append({
                    "time": "Evening",
                    "title": f"Sunset Panorama & Leisure in {city}",
                    "description": f"Sunset vantage point stroll followed by an authentic dinner at a recommended local restaurant.",
                    "tag": "Sunset & Leisure",
                })
                day_title = f"{city}: Heritage & Cultural Discovery"
                day_summary = f"Full day exploring heritage landmarks, traditional cuisine, and artisan crafts in {city}."
            elif len(day_atts) == 1:
                a1 = day_atts[0]
                activities.append({
                    "time": "Morning",
                    "title": f"Visit {a1['name']}",
                    "description": a1.get("description") or f"Morning exploration of {a1['name']}. Discover the rich history, architecture, and scenic surroundings.",
                    "tag": a1.get("category") or "Sightseeing",
                })
                activities.append({
                    "time": "Afternoon",
                    "title": f"Local Cuisine & Artisan Walk in {city}",
                    "description": f"Savor authentic regional dishes for lunch followed by a relaxed cultural walk.",
                    "tag": "Culture & Dining",
                })
                activities.append({
                    "time": "Evening",
                    "title": f"Sunset Leisure & Dining Promenade",
                    "description": f"Twilight stroll and a relaxing evening dinner in the heart of {city}.",
                    "tag": "Sunset & Leisure",
                })
                day_title = f"{city}: {a1['name']} & Cultural Discovery"
                day_summary = f"Dedicated visit to {a1['name']} with guided insights, local culinary tasting, and evening leisure."
            elif len(day_atts) == 2:
                a1, a2 = day_atts[0], day_atts[1]
                activities.append({
                    "time": "Morning",
                    "title": f"Explore {a1['name']}",
                    "description": a1.get("description") or f"Morning exploration of {a1['name']}. Discover the rich history, architecture, and scenic surroundings.",
                    "tag": a1.get("category") or "Heritage & Sights",
                })
                activities.append({
                    "time": "Afternoon",
                    "title": f"Tour {a2['name']}",
                    "description": a2.get("description") or f"Afternoon tour of {a2['name']}. Experience the prominent exhibits, heritage monuments, and peaceful environment.",
                    "tag": a2.get("category") or "Sightseeing",
                })
                activities.append({
                    "time": "Evening",
                    "title": f"Sunset Leisure & Authentic Dinner",
                    "description": f"Relaxing evening promenade near {a2['name']} followed by a curated regional dinner.",
                    "tag": "Sunset & Dining",
                })
                day_title = f"{city}: {a1['name']} & {a2['name']}"
                day_summary = f"Comprehensive day covering two premier attractions: {a1['name']} and {a2['name']} with fine local cuisine."
            else:
                a1, a2, a3 = day_atts[0], day_atts[1], day_atts[2]
                activities.append({
                    "time": "Morning",
                    "title": f"Explore {a1['name']}",
                    "description": a1.get("description") or f"Morning visit to {a1['name']}.",
                    "tag": a1.get("category") or "Sightseeing",
                })
                activities.append({
                    "time": "Afternoon",
                    "title": f"Tour {a2['name']}",
                    "description": a2.get("description") or f"Afternoon tour of {a2['name']}.",
                    "tag": a2.get("category") or "Culture & Sights",
                })
                activities.append({
                    "time": "Evening",
                    "title": f"Visit {a3['name']} & Evening Promenade",
                    "description": a3.get("description") or f"Twilight visit to {a3['name']} followed by dinner.",
                    "tag": a3.get("category") or "Evening Landmark",
                })
                att_names = [a["name"] for a in day_atts]
                day_title = f"{city}: {a1['name']}, {a2['name']} & Sights"
                day_summary = f"High-value day covering {', '.join(att_names[:3])} and surrounding cultural highlights."

        days.append({
            "day": day_num,
            "date": _format_day_date(day_num),
            "destination": city,
            "title": day_title,
            "summary": day_summary,
            "weather": _find_day_weather(day_num),
            "activities": activities,
            "transit": {
                "from": prev_city,
                "to": city,
                "mode": "Private AC Vehicle",
                "distance": None,
                "duration": None,
            } if has_transit else None,
        })

    # FINAL DAY: Strict Rest & Return Day (Zero Sightseeing)
    if duration_days > 1:
        last_city = destinations[-1] if destinations else "Destination"
        days.append({
            "day": duration_days,
            "date": _format_day_date(duration_days),
            "destination": last_city,
            "title": f"Rest Day & Return Journey to {origin_clean}",
            "summary": "Dedicated rest and recovery day. Zero sightseeing scheduled so you can rest comfortably at the hotel, sleep in, pack at your own pace, and travel home refreshed.",
            "weather": _find_day_weather(duration_days),
            "activities": [
                {
                    "time": "Morning",
                    "title": "Rest & Leisurely Hotel Breakfast",
                    "description": "Sleep in with no alarm, enjoy a relaxing breakfast at your hotel. Zero sightseeing activities planned to ensure complete rest and recovery.",
                    "tag": "Rest & Recovery",
                },
                {
                    "time": "Afternoon",
                    "title": "Relaxation, Packing & Hotel Check-out",
                    "description": "Take time packing comfortably, enjoy the hotel lounge or pool amenities, and check out without any stress or rush.",
                    "tag": "Relaxation & Leisure",
                },
                {
                    "time": "Evening",
                    "title": f"Airport Transfer & Return Flight to {origin_clean}",
                    "description": f"Private transfer to the airport or station for your possible flight back to {origin_clean}. Board your return transit relaxed and recharged.",
                    "tag": "Return Journey",
                },
            ],
            "transit": {
                "from": last_city,
                "to": origin_clean,
                "mode": "Return Flight / Transit",
                "duration": "Scheduled departure",
            },
        })

    return days


def _calculate_budget_breakdown(
    budget_section, user_budget, flights, hotels, travelers, duration_days=7,
    destinations=None, trip_type=None, currency="INR", occupancy=None, *,
    hotel_requests=(), flight_requests=(), incomplete=(), trip_start=None, trip_end=None,
):
    """Round each category once to two decimals, then sum compatible categories."""
    from decimal import Decimal, ROUND_HALF_UP
    from app.schemas.pricing import positive, stay_length

    def money(value):
        return Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)

    categories = []
    subtotal = Decimal(0)
    colors = ["#1B4332", "#2D6A4F", "#40916C", "#52B788", "#74C69D", "#B7E4C7"]

    def add(name, value, unit, provenance, basis, source=None):
        nonlocal subtotal
        amount = money(value) if value is not None else None
        if amount is not None and unit == currency:
            subtotal += amount
        categories.append(dict(name=name, currency=unit, provenance=provenance, source=source,
                               amount=float(amount) if amount is not None else None,
                               notes=basis, basis=basis, color=colors[len(categories)]))

    # Direction alone cannot identify an itinerary. Inspect even unpriced routes.
    flight_searches = {(r.get("departure_iata"), r.get("arrival_iata"), r.get("flight_date"),
                        r.get("return_date")) for r in flight_requests}
    uncertain_flights = "search_flights" in incomplete
    routes = {}
    # Use one compatible quote per leg, never combine alternative itineraries.
    legs = {}
    for f in flights:
        scope = f.get("fare_scope")
        journey = f.get("journey_scope")
        key = "round_trip" if journey == "round_trip" else f.get("direction", "outbound")
        route = (f.get("origin"), f.get("destination"), f.get("departure_date"),
                 f.get("return_departure_date"), f.get("leg_id"))
        if routes.setdefault(key, route) != route:
            uncertain_flights = True
        value = f.get("total_round_trip_price") if key == "round_trip" else None
        value = value if value is not None else f.get("price")
        if (scope not in ("group", "per_passenger") or not positive(value)
                or journey not in ("one_way", "round_trip") or not f.get("currency")
                or f.get("route_match") is False or f.get("price_source") not in ("retrieved", "estimated")
                or (scope == "group" and f.get("passenger_count") not in (None, travelers))):
            continue
        factor = travelers if scope == "per_passenger" else 1
        legs.setdefault(key, (Decimal(str(value)) * factor, f, f"{key} {value} × {factor} ({scope})"))

    roundtrip = trip_type in ("roundtrip", "round-trip") or (
        not trip_type and ("round_trip" in legs or "return" in legs))
    required = ["outbound"]
    if roundtrip:
        required = ["round_trip"] if "round_trip" in legs else ["outbound", "return"]
    if any(r.get("return_date") for r in flight_requests) and not roundtrip:
        uncertain_flights = True
    if set(routes) - set(required):
        uncertain_flights = True
    if "outbound" in routes and "return" in routes:
        origin, destination = routes["outbound"][:2]
        if routes["return"][:2] != (destination, origin):
            uncertain_flights = True
    if len(flight_searches) > 1:
        # Separate searches can prove a normal return journey only when
        # both directed routes and dates match the requested searches.
        covered = {(a, b, day, None) for a, b, day, _, _ in routes.values() if a and b and day}
        if set(routes) != {"outbound", "return"} or flight_searches != covered:
            uncertain_flights = True
    selected = [legs[k] for k in required if k in legs]
    if selected and len({f["currency"] for _, f, _ in selected}) == 1:
        provenance = "estimated" if any(f["price_source"] == "estimated" for _, f, _ in selected) else "retrieved"
        if len(selected) != len(required) or uncertain_flights:
            provenance = "partial"
        add("Flights", sum(v for v, _, _ in selected), selected[0][1]["currency"], provenance,
            " + ".join(note for _, _, note in selected)
            + (" (incomplete journey coverage)" if provenance == "partial" else ""),
            [f.get("provider") for _, f, _ in selected])
    else:
        add("Flights", None, None, "unavailable", "Missing comparable fares or passenger coverage")

    def stay_key(row):
        city = row.get("city") or row.get("destination_city") or ""
        return (city.strip().casefold(), row.get("check_in_date"), row.get("check_out_date"))

    # A city alone does not imply a required number of nights. Only combine
    # disjoint dated windows. Keep at most one compatible quote per window.
    windows = {stay_key(r) for r in hotel_requests}
    windows.update(stay_key(h) for h in hotels)
    cities = {d.strip().casefold() for d in destinations or ()}
    multi = len(windows) > 1 or len(cities) > 1
    uncertain = "search_hotels" in incomplete
    offers = {}
    for h in hotels:
        key = stay_key(h)
        if key in offers:
            continue
        scope = h.get("room_scope")
        if scope not in ("all_rooms", "per_room") or not h.get("currency") or h.get("price_source") not in ("retrieved", "estimated"):
            continue
        group = occupancy or Occupancy(adults=h.get("adults", travelers), requested_rooms=h.get("requested_rooms"))
        if h.get("effective_rooms", group.effective_rooms) != group.effective_rooms:
            continue
        rooms = group.effective_rooms if scope == "per_room" else 1
        try:
            nights = stay_length(h.get("check_in_date"), h.get("check_out_date")) or h.get("nights")
        except (TypeError, ValueError):
            continue
        value = h.get("total_price")
        periods = 1
        basis = "stay"
        if not positive(value):
            value = h.get("price_per_night")
            if multi and nights is None:
                continue
            periods = nights if nights is not None else duration_days - 1
            basis = "nightly" if nights else "nightly assuming days minus one"
        if not positive(value) or not positive(periods):
            continue
        source = "estimated" if (basis.endswith("minus one") or
                 (scope == "per_room" and group.requested_rooms is None)) else h["price_source"]
        amount = Decimal(str(value)) * Decimal(str(periods)) * rooms
        offers[key] = dict(city=h.get("city") or h.get("destination_city"),
                           check_in_date=key[1], check_out_date=key[2], room_scope=scope,
                           currency=h["currency"], amount=amount, provenance=source,
                           basis=f"{value} × {periods} ({basis}) × {rooms} ({scope})",
                           source=h.get("data_source"))

    if multi:
        if windows - offers.keys() or not cities.issubset({k[0] for k in offers}):
            uncertain = True
        dated = [row for key, row in offers.items() if all(key)]
        if len(dated) != len(offers):
            uncertain = True
        ordered = sorted(dated, key=lambda row: row["check_in_date"])
        stays = []
        for row in ordered:
            if stays and row["check_in_date"] != stays[-1]["check_out_date"]:
                uncertain = True
                if row["check_in_date"] < stays[-1]["check_out_date"]:
                    continue
            stays.append(row)
        if not stays and offers:
            # Undated quotes may overlap. Retain a single known amount only.
            stays.append(next(iter(offers.values())))
        elif stays:
            first, last = stays[0]["check_in_date"], stays[-1]["check_out_date"]
            if (stay_length(first, last) != duration_days - 1
                    or (trip_start and not trip_start.startswith("Day ") and trip_start != first)
                    or (trip_end and not trip_end.startswith("Day ") and trip_end != last)):
                uncertain = True
    else:
        stays = list(offers.values())
        if stays:
            start, end = stays[0]["check_in_date"], stays[0]["check_out_date"]
            # An explicit accommodation window takes precedence over travel dates.
            # Day labels and a duration alone do not require an overnight stay.
            explicit = any(all(stay_key(r)) for r in hotel_requests)
            if not explicit and trip_start and trip_end and not (
                    trip_start.startswith("Day ") or trip_end.startswith("Day ")):
                if trip_start != trip_end and (start, end) != (trip_start, trip_end):
                    uncertain = True

    units = {row["currency"] for row in stays}
    unit = next(iter(units)) if len(units) == 1 else currency
    compatible = [row for row in stays if row["currency"] == unit]
    if compatible:
        provenance = "estimated" if any(r["provenance"] == "estimated" for r in stays) else "retrieved"
        basis = " + ".join(row["basis"] for row in compatible)
        if uncertain or len(units) > 1:
            provenance = "partial"
            basis += " (incomplete stay or currency coverage)"
        add("Hotels & Accommodations", sum(r["amount"] for r in compatible), unit, provenance,
            basis, [r["source"] for r in compatible] if multi else compatible[0]["source"])
    else:
        add("Hotels & Accommodations", None, None, "unavailable", "Missing comparable stay or room coverage")
    categories[-1]["stays"] = [dict(row, amount=float(row["amount"])) for row in stays]

    days = duration_days
    add("Cab & Local Transit", 2400 + 1000 * days, "INR", "estimated", "2400 plus 1000/day", "local")
    add("Food & Dining", 1100 * travelers * days, "INR", "estimated", "1100/person/day", "local")
    add("Sightseeing & Entry Tickets", 500 * travelers * max(days-1, 1), "INR", "estimated",
        "500/person/touring day (minimum one)", "local")
    add("Miscellaneous", 1000 + 300 * travelers * days, "INR", "estimated", "1000 plus 300/person/day", "local")
    complete = all(c["currency"] == currency and c["provenance"] in ("retrieved", "estimated") for c in categories)
    difference = money(user_budget) - subtotal if complete and user_budget is not None else None
    within = difference >= 0 if difference is not None else None
    for c in categories:
        c["percentage"] = round(100 * c["amount"] / float(subtotal), 1) if complete else None
    return dict(user_budget=user_budget, currency=currency, currency_symbol="₹" if currency == "INR" else currency,
                estimated_total=float(subtotal) if complete else None, known_subtotal=float(subtotal),
                provenance="estimated" if complete else "partial", categories=categories,
                difference=float(difference) if difference is not None else None, is_within_budget=within,
                status_label="Unknown" if within is None else ("Within estimate" if within else "Over estimate"),
                status_color="gray" if within is None else ("emerald" if within else "rose"))
