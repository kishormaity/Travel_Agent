"""
Remote Hosted MCP Tool Permissions and Human-in-the-Loop Guardrails.
"""

from typing import Set, Dict

# Strict mapping of agents to allowed remote MCP tool names
REMOTE_AGENT_TOOL_PERMISSIONS: Dict[str, Set[str]] = {
    "flight_agent": {
        "flight_octotrip_search",
        "octotrip_search",
        "fli_search_flights",
        "fli_search_dates",
        "fli_find_airports",
        "search_flights",
        "search_dates",
    },
    "accommodation_agent": {
        "maqami_get_data_hotels",
        "maqami_get_data_hotel_search",
        "maqami_get_data_hotel",
        "maqami_get_data_reviews",
        "maqami_get_data_facilities",
        "maqami_get_data_hotels_semantic_search",
        "maqami_get_data_hotel_ask",
        "maqami_get_data_cities",
        "maqami_get_data_countries",
        # OBO Travel MCP Tools (Sole Accommodation MCP Provider)
        "obo_search_destinations",
        "obo_resolve_destination",
        "obo_search_hotels",
        "obo_get_hotel_details",
        "obo_get_hotel_offers",
        "obo_get_offer_policies",
        "obo_get_price_calendar",
        "obo_find_deals",
        "obo_plan_trips",
        "obo_get_trip_ideas",
        "obo_compare_hotels",
        "obo_search_flexible_dates",
        "obo_find_cheapest_weekends",
        # HasData MCP Tools (Google Hotels)
        "hasdata_google_travel_hotels_getGoogleHotels",
        "hasdata_hasdata_google_travel_hotels_getGoogleHotels",
    },
    "destination_agent": {
        "ticketlens_search_experiences",
        "ticketlens_search_tours",
        "ticketlens_get_tour",
        "ticketlens_search_pois",
        "ticketlens_get_poi",
        "ticketlens_health_check",
        # HasData MCP Tools (Google Maps Places & Reviews)
        "hasdata_google_maps_search_getSearchResults",
        "hasdata_google_maps_place_getPlaceDetails",
        "hasdata_google_maps_reviews_getPlaceReviews",
        "hasdata_hasdata_google_maps_search_performMapSearch",
        "hasdata_hasdata_google_maps_place_getPlaceDetails",
        "hasdata_hasdata_google_maps_reviews_getMapReviews",
        # Apify MCP Tools (City Tourism Attractions Finder)
        "apify_happitap_city_tourism_attractions_finder",
        "apify_happitap--city-tourism-attractions-finder",
        "apify_happitap~city-tourism-attractions-finder",
        "apify_fetch_actor_details",
    },
}

# Sensitive / irreversible operations requiring explicit Human-in-the-Loop confirmation
SENSITIVE_IRREVERSIBLE_TOOLS: Set[str] = {
    "maqami_post_rates_prebook",
    "maqami_cancel_hotel_booking",
    "maqami_cancelExperienceBooking",
    "maqami_put_bookings_bookingid_amend",
    "maqami_post_bookings_bookingid_alternative_prebooks",
}


def is_remote_tool_permitted(agent_name: str, tool_name: str) -> bool:
    """Verifies if an agent is authorized to invoke a specific remote MCP tool."""
    return (tool_name in REMOTE_AGENT_TOOL_PERMISSIONS.get(agent_name, ())
            and not requires_human_confirmation(tool_name))


# Only equivalent discovery operations may be substituted. Ambiguity fails closed.
ALIASES = {
    "search_flights": ("fli_search_flights",),
    "search_dates": ("fli_search_dates",),
    "octotrip_search": ("flight_octotrip_search",),
    "apify_happitap_city_tourism_attractions_finder": (
        "apify_happitap--city-tourism-attractions-finder",
        "apify_happitap~city-tourism-attractions-finder",
    ),
}
for names in REMOTE_AGENT_TOOL_PERMISSIONS.values():
    for name in names:
        if name.startswith("hasdata_") and not name.startswith("hasdata_hasdata_"):
            ALIASES[name] = ("hasdata_" + name,)
            ALIASES["hasdata_" + name] = (name,)


def requires_human_confirmation(tool_name: str) -> bool:
    """Checks if a tool performs an irreversible action (booking, cancellation, payment)."""
    return tool_name in SENSITIVE_IRREVERSIBLE_TOOLS
