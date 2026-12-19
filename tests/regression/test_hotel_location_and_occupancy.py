from unittest.mock import Mock
import httpx
import pytest
from app.tools import hotels
from app.agents.accommodation.normalizer import normalize_hasdata_property


@pytest.mark.parametrize("adults", range(1, 10))
def test_rooms(adults):
    row = normalize_hasdata_property({"name": "Inn"}, "Goa", adults=adults, rooms=4)
    assert row["recommended_rooms"] == (adults + 1) // 2
    assert row["requested_rooms"] == row["effective_rooms"] == 4
    assert row["occupancy_confirmed"] is False


@pytest.mark.parametrize("rooms", [0, -1])
def test_invalid_rooms(rooms):
    with pytest.raises(ValueError):
        normalize_hasdata_property({"name": "Inn"}, "Goa", rooms=rooms)


def test_rate_missing():
    row = normalize_hasdata_property({"name": "Inn", "totalRate": {"lowest": "ask desk"}}, "Goa")
    assert not row["live_rates_available"]


@pytest.fixture
def provider(monkeypatch):
    # Each mocked search starts with its own allowance, even on fast runners.
    from app.core import provider_limits
    monkeypatch.setattr(provider_limits, "limits", provider_limits.Limits())
    manager = Mock(return_value={"success": True, "data": {"json": {"properties": [{"name": "Inn"}]}}})
    monkeypatch.setattr(hotels.remote_mcp_manager, "execute_tool", manager)
    monkeypatch.setattr(hotels.settings, "hasdata_api_key", "fixture")
    monkeypatch.setattr(hotels._places_service.geocoding_service, "_cache", {})
    return manager


def search(city):
    return hotels.search_hotels.invoke(dict(city=city, adults=5, rooms=4,
        check_in_date="2027-01-01", check_out_date="2027-01-04"))


def geocode(monkeypatch, name, countries):
    features = [dict(properties=dict(city=name, country=c, country_code=k, lat=10, lon=20))
                for c, k in countries]
    monkeypatch.setattr(httpx.Client, "get", Mock(return_value=httpx.Response(
        200, json={"features": features}, request=httpx.Request("GET", "https://example.invalid"))))


@pytest.mark.parametrize("city,country,code", [
    ("Goa", "India", "in"), ("Jaipur", "India", "in"), ("Paris", "France", "fr"),
    ("London, United Kingdom", "United Kingdom", "gb"), ("Tokyo", "Japan", "jp"),
    ("Kochi, Japan", "Japan", "jp")])
def test_query(provider, monkeypatch, city, country, code):
    name = city.split(",")[0]
    geocode(monkeypatch, name, [(country, code)])
    result = search(city)
    args = provider.call_args.kwargs["arguments"]
    assert args == dict(q=f"{name}, {country}", adults=5, currency="INR",
                        checkInDate="2027-01-01", checkOutDate="2027-01-04")
    assert result.data[0]["country"] == country
    assert result.data[0]["provider_filters"] == {"adults": 5}


@pytest.mark.parametrize("matches", [[], [("Canada", "ca"), ("United States", "us")]])
def test_unresolved(provider, monkeypatch, matches):
    geocode(monkeypatch, "Exampletown", matches)
    assert not search("Exampletown").success
    provider.assert_not_called()


def test_fallback(provider, monkeypatch):
    geocode(monkeypatch, "Paris", [("France", "fr")])
    provider.return_value = {"success": False}
    fallback = Mock(return_value=[])
    monkeypatch.setattr(hotels._places_service, "search_places", fallback)
    assert search("Paris").success
    assert fallback.call_args.kwargs["location"]["country_code"] == "fr"

def test_requested_rooms_form():
    from app.api.v1.endpoints.trips import CreateTripRequest, trip_goal
    from app.services.trip_extractor import extract_structured_trip_data
    form = CreateTripRequest(destination="Jaipur", adults=5, children=1, rooms=4)
    assert "4 rooms" in trip_goal(form)
    data = extract_structured_trip_data(trip_goal(form), "Generated", form=form)
    assert data["occupancy"]["requested_rooms"] == 4
    assert data["occupancy"]["recommended_rooms"] == 3
    with pytest.raises(ValueError):
        CreateTripRequest(destination="Jaipur", adults=5, rooms=0)


def test_valid_rates_preserve_period_and_fees():
    prop = {"name":"Inn","totalRate":{"extractedLowest":7600},"ratePerNight":{"extractedLowest":3800},
            "taxesAndFees":450}
    row = normalize_hasdata_property(prop, "Jaipur", "2027-02-01", "2027-02-03", adults=5)
    assert row["total_price"] == 7600 and row["price_per_night"] == 3800
    assert row["taxes_and_fees"] == 450 and row["nights"] == 2
    assert row["room_scope"] == "unknown" and row["price_source"] == "retrieved"
