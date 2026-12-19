import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api_client(offline_attempts, monkeypatch):
    # Importing the chat router constructs a CoordinatorAgent immediately.
    from app import main
    monkeypatch.setattr(main, "_ensure_fli_running", lambda: None)
    with TestClient(main.app) as client:
        yield client


def test_health_endpoints(api_client):
    """Verify health and ready probes respond successfully."""
    res = api_client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"

    res_v1 = api_client.get("/api/v1/health")
    assert res_v1.status_code == 200
    assert res_v1.json()["status"] == "healthy"


def test_get_trip_default(api_client):
    """Verify GET /api/v1/trips/{trip_id} returns structured trip data."""
    from unittest.mock import Mock
    service = api_client.app.state.service
    service.coordinator.run_full = Mock(return_value={"final_response": "Synthetic Kerala itinerary"})
    session = api_client.post("/api/v1/session").json()
    headers = {"Authorization": "Bearer " + session["token"]}
    created = api_client.post("/api/v1/trips", headers=headers, json={
        "destination": "Kochi, Munnar, Alleppey, Kerala", "travelers": 3, "budget": 90000.0})
    assert created.status_code == 200
    res = api_client.get("/api/v1/trips/" + created.json()["trip_id"], headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "trip_id" in data
    assert "structured_data" in data
    assert data["status"] == data["structured_data"]["status"] == "estimated"
    assert data["destination"] == "Kochi, Munnar, Alleppey, Kerala"
    assert data["travelers"] == 3
    assert data["budget"] == 90000.0


def test_trip_extractor_function():
    """Verify extractor properly structures raw planner outcomes."""
    from app.services.trip_extractor import extract_structured_trip_data

    structured = extract_structured_trip_data(
        user_goal="Plan a 7-day Kerala trip for 3 adults from Delhi to Kochi, Munnar, Alleppey with budget ₹90,000",
        final_response="Trip Overview\nWonderful journey.\n\nFlight Details\nDEL to COK.",
        trip_id="test-123",
    )
    assert structured["trip_id"] == "test-123"
    assert "Kochi" in structured["destinations"]
    assert "Munnar" in structured["destinations"]
    assert "Alleppey" in structured["destinations"]
    assert structured["travelers"]["count"] == 3
    assert structured["budget"]["user_budget"] == 90000.0
    assert len(structured["itinerary"]) == 7


def test_owned_trips_and_conversation(api_client):
    from unittest.mock import Mock
    from uuid import uuid4
    service = api_client.app.state.service
    service.coordinator.run_full = Mock(return_value={"final_response": "Synthetic trip"})
    a, b = [{"Authorization": "Bearer " + api_client.post("/api/v1/session").json()["token"]}
            for _ in range(2)]
    path = "/api/v1/trips"
    assert api_client.get(path, headers=a).json() == []
    first = api_client.post(path, headers=a, json={"destination": "Goa"}).json()
    second = api_client.post(path, headers=b, json={"destination": "Delhi"}).json()
    assert first["conversation_id"] != second["conversation_id"]
    assert len(first["trip_id"]) == 37
    for headers, trip in [(a, first), (b, second)]:
        assert [t["trip_id"] for t in api_client.get(path, headers=headers).json()] == [trip["trip_id"]]
        assert api_client.get(path + "/" + trip["trip_id"], headers=headers).json() == trip
    for target in (first["trip_id"], "trip-" + uuid4().hex):
        res = api_client.get(path + "/" + target, headers=b)
        assert res.status_code == 404 and res.json()["code"] == "not_found"
    for endpoint in ("/chat", "/chat/stream"):
        for cid in (first["conversation_id"], str(uuid4())):
            res = api_client.post("/api/v1" + endpoint, headers=b,
                                  json={"message": "follow", "conversation_id": cid})
            assert res.status_code == 404 and res.json()["code"] == "not_found"
    assert service.coordinator.run_full.call_count == 2


def test_missing_invalid_expired_and_revoked(api_client):
    service = api_client.app.state.service
    now = [1700000000]
    service.clock = lambda: now[0]
    path = "/api/v1/trips"
    token = api_client.post("/api/v1/session").json()["token"]
    altered = token[:-1] + ("a" if token[-1] != "a" else "b")
    for header in ("", token, "Bearer " + altered, "Bearer " + token + ".extra", "Bearer " + "x"*200):
        assert api_client.get(path, headers={"Authorization": header}).status_code == 401
    headers = {"Authorization": "Bearer " + token}
    now[0] -= 1
    assert api_client.get(path, headers=headers).status_code == 401
    now[0] += 1
    assert api_client.get(path, headers=headers).status_code == 200
    assert api_client.delete("/api/v1/session", headers=headers).status_code == 200
    assert api_client.get(path, headers=headers).status_code == 401
    headers["Authorization"] = "Bearer " + api_client.post("/api/v1/session").json()["token"]
    now[0] += service.ttl
    assert api_client.get(path, headers=headers).status_code == 401
    assert not service.sessions
