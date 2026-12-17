"""
Accommodation Normalizer for HasData Google Hotels and Fallback Providers.
Extracts provider property names, ratings, live rates, GPS coordinates, and booking URLs.
Ensures transparent data classification and prevents synthetic pricing or classifications.
"""

import json
import re
from app.schemas.pricing import Occupancy, positive, stay_length
from typing import Any, Dict, List, Optional


def extract_raw_json(data: Any) -> Any:
    """Extract and parse JSON content from MCP TextContent blocks, strings, or structured dicts."""
    if data is None:
        return None
    if isinstance(data, list):
        if len(data) > 0 and isinstance(data[0], dict) and "text" in data[0]:
            merged_results = []
            for block in data:
                text_content = block.get("text", "")
                if text_content:
                    try:
                        parsed = json.loads(text_content)
                        merged_results.append(parsed)
                    except Exception:
                        pass
            if len(merged_results) == 1:
                return merged_results[0]
            elif len(merged_results) > 1:
                return merged_results
        return data
    if isinstance(data, str):
        try:
            return json.loads(data)
        except Exception:
            return data
    return data


def _rate(number, display, currency):
    if number is not None:
        return positive(number)
    text = str(display or "").strip().removeprefix(currency or "").strip()
    if currency == "INR":
        text = text.removeprefix("₹").strip()
    if re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        return positive(text.replace(",", ""))
    return None


def normalize_hasdata_property(
    prop: Dict[str, Any],
    city: str,
    check_in_date: Optional[str] = None,
    check_out_date: Optional[str] = None,
    adults: int = 2,
    rooms: Optional[int] = None,
    currency: Optional[str] = "INR",
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """Normalize a single HasData Google Hotels property dictionary into a unified schema, preserving all non-null fields."""
    name = prop.get("name") or f"Accommodation in {city}"
    hotel_class = prop.get("hotelClass") or prop.get("extractedHotelClass")
    rating = prop.get("overallRating")
    reviews = prop.get("reviews")
    location_rating = prop.get("locationRating")
    property_type = prop.get("type")

    # Rate parsing
    rate_per_night_obj = prop.get("ratePerNight") or {}
    total_rate_obj = prop.get("totalRate") or {}

    nightly_num = rate_per_night_obj.get("extractedLowest") if isinstance(rate_per_night_obj, dict) else None
    nightly_str = rate_per_night_obj.get("lowest") if isinstance(rate_per_night_obj, dict) else None

    total_num = total_rate_obj.get("extractedLowest") if isinstance(total_rate_obj, dict) else None
    total_str = total_rate_obj.get("lowest") if isinstance(total_rate_obj, dict) else None

    currency = prop.get("currency") or currency
    nightly_num = _rate(nightly_num, nightly_str, currency)
    total_num = _rate(total_num, total_str, currency)
    has_live_rates = bool(nightly_num or total_num)

    gps = prop.get("gpsCoordinates") or {}
    lat = gps.get("latitude") if isinstance(gps, dict) else None
    lon = gps.get("longitude") if isinstance(gps, dict) else None

    link = prop.get("link")

    occupancy = Occupancy(adults=adults, requested_rooms=rooms)

    # Images extraction
    images_list = prop.get("images", [])
    first_image = None
    if images_list and isinstance(images_list, list) and len(images_list) > 0:
        if isinstance(images_list[0], dict):
            first_image = images_list[0].get("originalImage") or images_list[0].get("thumbnail")
        elif isinstance(images_list[0], str):
            first_image = images_list[0]

    nights = stay_length(check_in_date, check_out_date)
    pricing_notice = (
        "Retrieved Google Hotels quote. Confirm coverage and availability."
        if has_live_rates
        else "Property discovered via Google Hotels; live rates not available for these dates, verify directly on booking sites."
    )

    return {
        "property_name": name,
        "name": name,
        "destination_city": city,
        "address": prop.get("address"), "description": prop.get("description"),
        "city": city,
        "state": None,
        "country": country,
        "latitude": lat,
        "longitude": lon,
        "hotel_class": hotel_class,
        "rating": rating,
        "reviews": reviews,
        "location_rating": location_rating,
        "property_type": property_type,
        "price_per_night": nightly_num,
        "price_per_night_formatted": nightly_str,
        "total_price": total_num,
        "total_price_formatted": total_str,
        "currency": currency,
        "room_scope": "unknown",
        "price_source": "retrieved" if has_live_rates else "unavailable",
        "taxes_and_fees": prop.get("taxesAndFees"),
        "rate_details": {"nightly": rate_per_night_obj, "stay": total_rate_obj},
        "booking_url": link,
        "image_url": first_image,
        "images": images_list if isinstance(images_list, list) else [],
        "amenities": prop.get("amenities") or [],
        "excluded_amenities": prop.get("excludedAmenities") or [],
        "essential_info": prop.get("essentialInfo") or [],
        "nearby_places": prop.get("nearbyPlaces") or [],
        "prices": prop.get("prices") or [],
        "check_in_time": prop.get("checkInTime"),
        "check_out_time": prop.get("checkOutTime"),
        "deals": prop.get("dealType") or prop.get("deals"),
        "data_source": "HasData (Google Hotels)",
        "live_rates_available": has_live_rates,
        "pricing_notice": pricing_notice,
        "check_in_date": check_in_date,
        "check_out_date": check_out_date,
        "nights": nights,
        **occupancy.details(filtered=True),
    }


def normalize_hasdata_hotel_results(
    raw_response: Any,
    city: str,
    check_in_date: Optional[str] = None,
    check_out_date: Optional[str] = None,
    adults: int = 2,
    rooms: Optional[int] = None,
    currency: Optional[str] = "INR",
    limit: Optional[int] = None,
    country: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Parse raw HasData response and return all normalized hotel dictionaries sorted by lowest price first."""
    data = extract_raw_json(raw_response)
    if not data or not isinstance(data, dict):
        return []

    json_body = data.get("json", data)
    if not isinstance(json_body, dict):
        return []

    properties = json_body.get("properties", [])
    if not properties or not isinstance(properties, list):
        return []

    normalized_hotels = []
    seen_names = set()

    for p in properties:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        norm = normalize_hasdata_property(
            p,
            city=city,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            adults=adults,
            rooms=rooms,
            currency=currency, country=country,
        )
        name_key = norm["name"].strip().lower()
        if name_key in seen_names:
            continue
        seen_names.add(name_key)
        normalized_hotels.append(norm)

    priced = [h for h in normalized_hotels if h["live_rates_available"]]
    if priced and len({h["currency"] for h in priced}) == 1:
        for field in ("total_price", "price_per_night"):
            if all(h[field] for h in priced):
                normalized_hotels.sort(key=lambda h: h[field] or float("inf"))
                break
    return normalized_hotels[:limit]
