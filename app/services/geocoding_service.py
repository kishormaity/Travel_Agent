from app.core.provider_limits import check_response
from app.core import operations as ops
import httpx
from typing import Dict, Optional
from loguru import logger

from app.config import GEOAPIFY_API_KEY


# Canonical known location registry for deterministic coordinates and metadata
CANONICAL_LOCATIONS: Dict[str, dict] = {
    "kochi": {
        "place_id": "canonical_kochi_kerala",
        "city": "Kochi",
        "state": "Kerala",
        "country": "India",
        "country_code": "in",
        "postcode": "682001",
        "formatted_address": "Kochi, Kerala, India",
        "latitude": 9.9679032,
        "longitude": 76.2444378,
        "timezone": "Asia/Kolkata",
    },
    "cochin": {
        "place_id": "canonical_kochi_kerala",
        "city": "Kochi",
        "state": "Kerala",
        "country": "India",
        "country_code": "in",
        "postcode": "682001",
        "formatted_address": "Kochi, Kerala, India",
        "latitude": 9.9679032,
        "longitude": 76.2444378,
        "timezone": "Asia/Kolkata",
    },
    "munnar": {
        "place_id": "canonical_munnar_kerala",
        "city": "Munnar",
        "state": "Kerala",
        "country": "India",
        "country_code": "in",
        "postcode": "685612",
        "formatted_address": "Munnar, Kerala, India",
        "latitude": 10.0869959,
        "longitude": 77.0600915,
        "timezone": "Asia/Kolkata",
    },
    "alleppey": {
        "place_id": "canonical_alleppey_kerala",
        "city": "Alappuzha",
        "state": "Kerala",
        "country": "India",
        "country_code": "in",
        "postcode": "688001",
        "formatted_address": "Alappuzha (Alleppey), Kerala, India",
        "latitude": 9.498073,
        "longitude": 76.338863,
        "timezone": "Asia/Kolkata",
    },
    "alappuzha": {
        "place_id": "canonical_alleppey_kerala",
        "city": "Alappuzha",
        "state": "Kerala",
        "country": "India",
        "country_code": "in",
        "postcode": "688001",
        "formatted_address": "Alappuzha, Kerala, India",
        "latitude": 9.498073,
        "longitude": 76.338863,
        "timezone": "Asia/Kolkata",
    },
    "delhi": {
        "place_id": "canonical_delhi_india",
        "city": "New Delhi",
        "state": "Delhi",
        "country": "India",
        "country_code": "in",
        "postcode": "110001",
        "formatted_address": "New Delhi, Delhi, India",
        "latitude": 28.6138954,
        "longitude": 77.2090057,
        "timezone": "Asia/Kolkata",
    },
    "new delhi": {
        "place_id": "canonical_delhi_india",
        "city": "New Delhi",
        "state": "Delhi",
        "country": "India",
        "country_code": "in",
        "postcode": "110001",
        "formatted_address": "New Delhi, Delhi, India",
        "latitude": 28.6138954,
        "longitude": 77.2090057,
        "timezone": "Asia/Kolkata",
    },
    "jaipur": {
        "place_id": "canonical_jaipur_rajasthan",
        "city": "Jaipur",
        "state": "Rajasthan",
        "country": "India",
        "country_code": "in",
        "postcode": "302001",
        "formatted_address": "Jaipur, Rajasthan, India",
        "latitude": 26.9124,
        "longitude": 75.7873,
        "timezone": "Asia/Kolkata",
    },
    "jodhpur": {
        "place_id": "canonical_jodhpur_rajasthan",
        "city": "Jodhpur",
        "state": "Rajasthan",
        "country": "India",
        "country_code": "in",
        "postcode": "342001",
        "formatted_address": "Jodhpur, Rajasthan, India",
        "latitude": 26.2389,
        "longitude": 73.0243,
        "timezone": "Asia/Kolkata",
    },
    "udaipur": {
        "place_id": "canonical_udaipur_rajasthan",
        "city": "Udaipur",
        "state": "Rajasthan",
        "country": "India",
        "country_code": "in",
        "postcode": "313001",
        "formatted_address": "Udaipur, Rajasthan, India",
        "latitude": 24.5854,
        "longitude": 73.7125,
        "timezone": "Asia/Kolkata",
    },
    "bengaluru": {
        "place_id": "canonical_bengaluru_karnataka",
        "city": "Bengaluru",
        "state": "Karnataka",
        "country": "India",
        "country_code": "in",
        "postcode": "560001",
        "formatted_address": "Bengaluru, Karnataka, India",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "timezone": "Asia/Kolkata",
    },
    "bangalore": {
        "place_id": "canonical_bengaluru_karnataka",
        "city": "Bengaluru",
        "state": "Karnataka",
        "country": "India",
        "country_code": "in",
        "postcode": "560001",
        "formatted_address": "Bengaluru, Karnataka, India",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "timezone": "Asia/Kolkata",
    },
    "mumbai": {
        "place_id": "canonical_mumbai_maharashtra",
        "city": "Mumbai",
        "state": "Maharashtra",
        "country": "India",
        "country_code": "in",
        "postcode": "400001",
        "formatted_address": "Mumbai, Maharashtra, India",
        "latitude": 19.0760,
        "longitude": 72.8777,
        "timezone": "Asia/Kolkata",
    },
    "goa": {
        "place_id": "canonical_goa_india",
        "city": "Panaji",
        "state": "Goa",
        "country": "India",
        "country_code": "in",
        "postcode": "403001",
        "formatted_address": "Goa, India",
        "latitude": 15.4909,
        "longitude": 73.8278,
        "timezone": "Asia/Kolkata",
    },
    "kolkata": {
        "place_id": "canonical_kolkata_wb",
        "city": "Kolkata",
        "state": "West Bengal",
        "country": "India",
        "country_code": "in",
        "postcode": "700001",
        "formatted_address": "Kolkata, West Bengal, India",
        "latitude": 22.5726,
        "longitude": 88.3639,
        "timezone": "Asia/Kolkata",
    },
}

class GeocodingService:
    """
    Handles robust communication with the Geoapify Geocoding API,
    with canonical destination fallback, country-context disambiguation, and caching.
    """

    BASE_URL = "https://api.geoapify.com/v1/geocode/search"
    from threading import Lock
    _cache_lock = Lock()
    _cache = {}
    capacity = 256
    ttl = 3600

    def remember(self,key,row):
        import time
        with self._cache_lock:
            if key not in self._cache and len(self._cache)>=self.capacity:
                del self._cache[next(iter(self._cache))]
            self._cache[key]=(time.monotonic()+self.ttl,row.copy())
        return row.copy()


    def __init__(self):
        self.api_key = GEOAPIFY_API_KEY

    def get_coordinates(
        self,
        city: str,
        country_context: Optional[str] = None,
    ) -> dict:
        """
        Convert a city name into latitude and longitude with country context validation.
        Correctly distinguishes ambiguous names like 'Kochi, Kerala, India' vs 'Kochi, Japan'.
        """
        if not city or not city.strip():
            raise ValueError("City cannot be empty.")

        clean_query = city.strip()
        import time
        cache_key = (self.BASE_URL,clean_query.casefold(),(country_context or "").casefold())
        with self._cache_lock:
            entry = self._cache.get(cache_key)
            if entry and entry[0]>time.monotonic():
                ops.record("geo_hit")
                return entry[1].copy()
            self._cache.pop(cache_key,None)
        ops.record("geo_miss")

        from babel import Locale
        territories = Locale.parse("en").territories
        codes = {v.casefold(): k.lower() for k, v in territories.items() if len(k) == 2}
        codes.update({"uk": "gb", "usa": "us", **{k.lower(): k.lower() for k in territories if len(k) == 2}})
        parts = [p.strip().casefold() for p in clean_query.split(",")]
        name = parts[0]
        if not name or not any(c.isalpha() for c in name):
            raise ValueError("Invalid location")
        context = codes.get((country_context or "").casefold())
        explicit = codes.get(parts[-1]) if len(parts) > 1 else None
        if context and explicit and context != explicit:
            raise ValueError("Conflicting country information")
        country = explicit or context
        regions = parts[1:-1] if explicit else parts[1:]
        loc = CANONICAL_LOCATIONS.get(name)
        if loc and country in (None, "in") and all(r == loc["state"].casefold() for r in regions):
            return self.remember(cache_key,loc)

        params = {"text": clean_query, "limit": 5, "apiKey": self.api_key}
        if country:
            params["filter"] = f"countrycode:{country}"

        try:
            with httpx.Client(timeout=ops.remaining(10.0)) as client:
                ops.travel_attempt("geoapify")
                response = client.get(self.BASE_URL, params=params)

                check_response(response, "geoapify")
                response.raise_for_status()
                data = response.json()

            from app.schemas.api.response_models import GeocodingResponseModel
            validated = GeocodingResponseModel.model_validate(data)
            features = validated.features

            matches = {}
            for feature in features:
                p = feature.properties
                code = (p.country_code or "").lower()
                if not p.country or not code or (country and code != country):
                    continue
                if codes.get(p.country.casefold(), code) != code:
                    continue
                if not (-90 <= p.lat <= 90 and -180 <= p.lon <= 180):
                    continue
                state = (p.state or "").casefold()
                if name not in ((p.city or "").casefold(), state) or any(r != state for r in regions):
                    continue
                matches[code, state, p.place_id or (p.lat, p.lon)] = p
            if len(matches) != 1:
                raise ValueError(f"Unknown or ambiguous location '{city}'. Specify city, state and country.")
            properties = next(iter(matches.values()))

            result = {
                "place_id": properties.place_id,
                "city": properties.city or city,
                "state": properties.state,
                "country": properties.country,
                "country_code": properties.country_code,
                "postcode": properties.postcode,
                "formatted_address": properties.formatted,
                "latitude": properties.lat,
                "longitude": properties.lon,
                "timezone": properties.timezone.name if properties.timezone else None,
            }

            self.remember(cache_key,result)
            logger.info(f"Successfully geocoded '{city}' -> {result['formatted_address']} ({result['country']}).")
            return result

        except httpx.HTTPStatusError as error:
            logger.error("Geocoding failed")
            raise Exception(f"Unable to geocode '{city}' (HTTP {error.response.status_code}).") from error

        except httpx.RequestError as error:
            logger.error(error)
            raise Exception("Unable to connect to Geoapify.") from error

        except Exception as error:
            logger.exception(error)
            raise
