import pytest
from app.agents.accommodation.normalizer import normalize_hasdata_property
from app.services.currency_service import CurrencyService
from app.services.trip_extractor import extract_structured_trip_data


def test_deterministic_budget_sum_exact():
    res = extract_structured_trip_data(
        user_goal="Plan a 3-day trip from Kolkata (CCU) to Bangalore (BLR) for 2 adults with budget ₹45,000",
        final_response="Overview\nGreat trip.",
        trip_id="reg-budget-1",
    )
    budget = res["budget"]
    cat_sum = sum(c["amount"] for c in budget["categories"])
    assert cat_sum == budget["estimated_total"]


@pytest.mark.xfail(reason="ISSUE-04: Accommodation normalizer uses floor division (5 adults -> 2 rooms instead of 3)", strict=True)
def test_five_adults_require_three_rooms():
    prop = normalize_hasdata_property({"name": "Test Hotel"}, city="Jaipur", adults=5)
    assert prop["recommended_rooms"] == 3


@pytest.mark.xfail(reason="ISSUE-09: CurrencyService does not short-circuit same-currency conversion", strict=True)
def test_same_currency_conversion_short_circuits(monkeypatch):
    from unittest.mock import Mock
    import httpx
    get = Mock(return_value=httpx.Response(200, json={
        "amount": 1000, "base": "INR", "rates": {"INR": 1000}, "date": "2026-12-16",
    }, request=httpx.Request("GET", "https://example.invalid")))
    monkeypatch.setattr(httpx.Client, "get", get)
    svc = CurrencyService()
    res = svc.convert_currency(1000.0, "INR", "INR")
    assert res["converted_amount"] == 1000.0
    get.assert_not_called()
