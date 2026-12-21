from app.core.provider_limits import check_response, usage
from app.core import operations as ops
import datetime
from typing import Optional, List, Dict, Any
import httpx
from loguru import logger

from app.config import (
    WEATHER_API_KEY,
    WEATHER_API_BASE_URL,
)

WMO_WEATHER_CODES: Dict[int, tuple[str, str]] = {
    0: ("Clear Sky", "Pleasant, clear skies throughout the day. Perfect for outdoor sightseeing and monument visits."),
    1: ("Mainly Clear", "Mostly sunny with occasional light clouds. Excellent conditions for photography and walking tours."),
    2: ("Partly Cloudy", "Comfortable partly cloudy weather. Great daytime conditions; light layers recommended."),
    3: ("Overcast", "Cloudy skies with mild temperatures. Ideal for comfortable daytime walking without intense direct sun."),
    45: ("Foggy", "Morning fog clearing by midday. Allow extra transit time for early morning drives."),
    48: ("Depositing Rime Fog", "Cool, misty fog conditions in the early hours."),
    51: ("Light Drizzle", "Intermittent light drizzle. Keep a compact umbrella handy for outdoor walks."),
    53: ("Moderate Drizzle", "Passing drizzle; indoor museum or palace visits recommended during wet spells."),
    55: ("Dense Drizzle", "Sustained light rain. Light rain jacket recommended."),
    61: ("Slight Rain", "Light rain showers expected. Plan afternoon indoor activities or cafe breaks."),
    63: ("Moderate Rain", "Steady rain showers. Carry waterproof gear; explore indoor cultural attractions."),
    65: ("Heavy Rain", "Heavy rainfall expected. Schedule museum and gallery visits during peak rain."),
    71: ("Slight Snow", "Light snow flurries. Warm winter attire and insulated boots recommended."),
    73: ("Moderate Snow", "Steady snowfall creating scenic winter landscapes. Dress warmly in thermal layers."),
    75: ("Heavy Snow", "Heavy snowfall; check mountain road passes and mountain transport schedules."),
    80: ("Light Showers", "Scattered light showers. Mostly clear between brief rain spells."),
    81: ("Moderate Showers", "Passing rain showers with dry intervals."),
    82: ("Violent Showers", "Intense short-lived rain downpours. Plan flexible indoor backup itineraries."),
    95: ("Thunderstorm", "Thunderstorm activity possible. Stay indoors during storms; enjoy hotel dining or indoor exhibits."),
    96: ("Thunderstorm with Hail", "Severe weather with hail. Avoid outdoor excursions during storm windows."),
}


class WeatherService:
    """
    Handles weather forecast retrieval, delivering day-by-day weather
    forecasts for requested travel dates using WeatherAPI and Open-Meteo.
    """

    def __init__(self):
        self.api_key = WEATHER_API_KEY
        self.base_url = WEATHER_API_BASE_URL

    def _get_coordinates_and_location(self, city):
        from app.services.geocoding_service import GeocodingService
        try:
            loc = GeocodingService().get_coordinates(city)
            return loc["latitude"], loc["longitude"], loc["city"], loc["state"], loc["country"]
        except ValueError:
            raise
        except Exception:
            # Retain the Open-Meteo geocoder when the primary service is offline.
            with httpx.Client(timeout=ops.remaining(8)) as client:
                ops.travel_attempt("openmeteo")
                response = client.get("https://geocoding-api.open-meteo.com/v1/search",
                                      params={"name": city, "count": 5})
                check_response(response, "openmeteo")
                response.raise_for_status()
                results = response.json().get("results", [])
                if len(results) != 1:
                    raise ValueError("Weather location unresolved")
                row = results[0]
                if "," in city:
                    parts=[part.strip().casefold() for part in city.split(",")]
                    if (parts[0]!=str(row.get("name")).casefold() or
                        parts[-1]!=str(row.get("country")).casefold() or
                        any(s!=str(row.get("admin1")).casefold() for s in parts[1:-1])):
                        raise ValueError("Weather location unresolved")
                return row["latitude"], row["longitude"], row["name"], row.get("admin1"), row.get("country")

    def get_weather_forecast(self, city, start_date=None, end_date=None, days=None):
        today = datetime.date.today()
        if not any((start_date, end_date, days)) and self.api_key and self.base_url:
            try:
                with httpx.Client(timeout=ops.remaining(8)) as client:
                    ops.travel_attempt("weatherapi")
                    response = client.get(f"{self.base_url}/current.json", params={"key": self.api_key, "q": city})
                    check_response(response, "weatherapi")
                    response.raise_for_status()
                    payload = response.json()
                    obs = payload["current"]
                    if "," in city:
                        parts = [s.strip().casefold() for s in city.split(",")]
                        loc = payload["location"]
                        if (parts[0]!=loc["name"].casefold() or parts[-1]!=str(loc.get("country")).casefold()
                                or any(s!=str(loc.get("region")).casefold() for s in parts[1:-1])):
                            raise ValueError("Weather location unresolved")
                    if obs.get("last_updated") and obs.get("temp_c") is not None:
                        return dict(city=payload["location"]["name"], country=payload["location"].get("country"),
                                    temperature_c=obs["temp_c"], condition=obs.get("condition", {}).get("text"),
                                    observation_time=obs["last_updated"], provider="WeatherAPI",
                                    data_type="realtime_observation", historical_climate_data_available=False,
                                    forecast_notice="Current conditions. Not a forecast for future travel.")
            except ops.QuotaExceeded:
                if "weatherapi" not in (usage.get() or {}).get("blocked", {}):
                    raise
            except (httpx.HTTPError, KeyError, ValueError):
                logger.warning("Current observation unavailable, trying daily weather")

        start = datetime.date.fromisoformat(start_date) if start_date else today
        end = datetime.date.fromisoformat(end_date) if end_date else start + datetime.timedelta(days=(days or 1)-1)
        if not 0 <= (end-start).days < 31:
            raise ValueError("Weather range must be 1 to 31 days")
        lat, lon, name, region, country = self._get_coordinates_and_location(city)
        requested = [start + datetime.timedelta(days=n) for n in range((end-start).days+1)]
        params = dict(latitude=lat, longitude=lon, timezone="auto",
                      daily=["temperature_2m_max", "temperature_2m_min", "weather_code"])
        errors = []

        def fetch(url, **extra):
            try:
                with httpx.Client(timeout=ops.remaining(10)) as client:
                    ops.travel_attempt("openmeteo")
                    response = client.get(url, params={**params, **extra})
                    if response.status_code != 200:
                        check_response(response, "openmeteo")
                        response.raise_for_status()
                    daily = response.json()["daily"]
                    return {key: {k: v[i] for k, v in daily.items() if isinstance(v, list) and i < len(v)}
                            for i, key in enumerate(daily["time"])}
            except ops.QuotaExceeded as exc:
                if "openmeteo" not in (usage.get() or {}).get("blocked", {}):
                    raise
                errors.append(exc)
                return {}
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                errors.append(exc)
                return {}

        forecast = {}
        if start <= today + datetime.timedelta(days=15) and end >= today:
            forecast = fetch("https://api.open-meteo.com/v1/forecast", forecast_days=16,
                             daily=params["daily"] + ["precipitation_probability_max"])
        archive = {}
        for day in requested:
            if day < today:
                archive[day] = day
            elif day > today + datetime.timedelta(days=15):
                for year in range(today.year, today.year - 9, -1):
                    try:
                        source = day.replace(year=year)
                    except ValueError:
                        continue
                    if source < today:
                        archive[day] = source
                        break
        historical = {}
        if archive:
            historical = fetch("https://archive-api.open-meteo.com/v1/archive",
                               start_date=min(archive.values()).isoformat(), end_date=max(archive.values()).isoformat())
        rows = []
        for index, day in enumerate(requested, 1):
            source = archive.get(day, day).isoformat()
            record = (historical if day in archive else forecast).get(source, {})
            kind = "forecast" if day not in archive else ("historical" if day < today else "seasonal_estimate")
            high, low = record.get("temperature_2m_max"), record.get("temperature_2m_min")
            condition, advice = WMO_WEATHER_CODES.get(record.get("weather_code"), (None, None))
            if high is None and low is None and not condition:
                kind, source = "unavailable", None
            rain = record.get("precipitation_probability_max") if kind == "forecast" else None
            rows.append(dict(date=day.isoformat(), source_date=source, day_number=index, day_name=day.strftime("%A"),
                             formatted_date=day.strftime("%a, %b %d"), data_type=kind, condition=condition,
                             temp_max_c=high, temp_min_c=low, precipitation_probability=rain, recommendation=advice))
        kinds = {row["data_type"] for row in rows}
        if errors and kinds == {"unavailable"}:
            raise errors[0]
        return dict(city=name, region=region, country=country, provider="Open-Meteo",
                    start_date=start.isoformat(), end_date=end.isoformat(), duration_days=len(rows),
                    daily_forecast=rows, data_type=next(iter(kinds)) if len(kinds)==1 else "mixed",
                    observation_time=None, historical_climate_data_available=bool(historical),
                    forecast_summary="Daily data types: " + ", ".join(sorted(kinds)))

    def get_current_weather(
        self,
        city: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch day-by-day weather forecast for the requested city and dates.
        """
        return self.get_weather_forecast(
            city=city,
            start_date=start_date,
            end_date=end_date,
            days=days,
        )

    async def get_current_weather_async(
        self,
        city: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Asynchronous wrapper to fetch weather forecast.
        """
        return self.get_weather_forecast(
            city=city,
            start_date=start_date,
            end_date=end_date,
            days=days,
        )
