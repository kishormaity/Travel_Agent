import datetime
from unittest.mock import Mock
import httpx
from app.services.weather_service import WeatherService


def test_seasonal(monkeypatch):
    class Today(datetime.date):
        @classmethod
        def today(cls):
            return cls(2026, 1, 1)
    monkeypatch.setattr(datetime, "date", Today)
    svc = WeatherService()
    monkeypatch.setattr(svc, "_get_coordinates_and_location", lambda city: (10,20,city,"","India"))
    def fixture(url, **kwargs):
        day = "2026-01-01" if "forecast" in url else "2025-03-02"
        return httpx.Response(200, json={"daily": {"time":[day], "temperature_2m_max":[30],
             "temperature_2m_min":[20], "weather_code":[1], "precipitation_probability_max":[15]}})
    monkeypatch.setattr(httpx.Client, "get", Mock(side_effect=fixture))
    days = svc.get_weather_forecast("Goa", "2027-03-01", "2027-03-02")["daily_forecast"]
    assert days[0]["data_type"] == "unavailable"
    assert days[1]["data_type"] == "seasonal_estimate"
    assert days[1]["date"] == "2027-03-02" and days[1]["source_date"] == "2025-03-02"
    assert days[1]["precipitation_probability"] is None
    assert svc.get_weather_forecast("Goa","2026-01-01")["daily_forecast"][0]["data_type"] == "forecast"
    historical = svc.get_weather_forecast("Goa","2025-03-02")["daily_forecast"][0]
    assert historical["data_type"] == "historical" and historical["date"] == historical["source_date"]
    assert historical["precipitation_probability"] is None
