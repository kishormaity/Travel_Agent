import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from app.mcp.remote.manager import RemoteMCPClientManager


def test_unauthorized_tool_blocked_before_invocation():
    class FakeTool:
        async def ainvoke(self, args):
            return {"ok": True}

    mgr = RemoteMCPClientManager()
    mgr._tools_cache["hasdata_restricted_tool"] = FakeTool()
    res = asyncio.run(mgr.aexecute_tool("flight_agent", "restricted_tool", {"x": 1}))
    assert res["success"] is False
    assert res.get("security_violation") is True


@pytest.mark.parametrize("agent,requested,registered,allowed", [
    ("flight_agent", "fli_search_flights", "fli_search_flights", True),
    ("flight_agent", "search_flights", "fli_search_flights", True),
    ("accommodation_agent", "hasdata_google_travel_hotels_getGoogleHotels",
     "hasdata_hasdata_google_travel_hotels_getGoogleHotels", True),
    ("destination_agent", "apify_happitap_city_tourism_attractions_finder",
     "apify_attraction_payment", False),
    ("flight_agent", "fli_cancel", "fli_cancel", False),
    ("flight_agent", "fli_search_flights", "fli_payment", False),
    ("accommodation_agent", "obo_create_booking_link", "obo_create_booking_link", False),
    ("unknown", "fli_search_flights", "fli_search_flights", False),
    ("destination_agent", "search_flights", "fli_search_flights", False),
])
def test_authorize_canonical(agent, requested, registered, allowed):
    mgr = RemoteMCPClientManager()
    tool = Mock(args_schema={"type": "object", "required": ["q"]}, ainvoke=AsyncMock(return_value=[]))
    tool.name = registered
    mgr._tools_cache[registered] = tool
    res = asyncio.run(mgr.aexecute_tool(agent, requested, {"q": "demo"}, user_confirmed=True))
    assert tool.ainvoke.await_count == int(allowed)
    assert res["success"] is allowed


def test_invalid_arguments_and_ambiguous_alias():
    mgr = RemoteMCPClientManager()
    name = "hasdata_google_travel_hotels_getGoogleHotels"
    tool = Mock(args_schema={"type": "object", "required": ["q"], "properties": {"q": {"type": "string"}}},
                ainvoke=AsyncMock(return_value=[]))
    tool.name = name
    mgr._tools_cache[name] = tool
    assert not asyncio.run(mgr.aexecute_tool("accommodation_agent", name, {"q": 2}))["success"]
    other = Mock(args_schema=tool.args_schema, ainvoke=AsyncMock(return_value=[]))
    other.name = "hasdata_" + name
    mgr._tools_cache[other.name] = other
    assert not asyncio.run(mgr.aexecute_tool("accommodation_agent", name, {"q": "test"}))["success"]
    tool.ainvoke.assert_not_awaited()
    other.ainvoke.assert_not_awaited()


def test_explicit_alias_cannot_grant_permission(monkeypatch):
    from app.mcp.remote.permissions import ALIASES
    mgr = RemoteMCPClientManager()
    canonical = "maqami_cancel_hotel_booking"
    tool = Mock(args_schema={"type": "object"}, ainvoke=AsyncMock())
    tool.name = canonical
    mgr._tools_cache[canonical] = tool
    monkeypatch.setitem(ALIASES, "obo_search_hotels", (canonical,))
    for requested in ("obo_search_hotels", canonical):
        result = asyncio.run(mgr.aexecute_tool("accommodation_agent", requested, {}, user_confirmed=True))
        assert not result["success"] and result["security_violation"]
    tool.ainvoke.assert_not_awaited()


def test_registered_object_must_match_authorized_name():
    mgr = RemoteMCPClientManager()
    tool = Mock(args_schema={"type": "object"}, ainvoke=AsyncMock())
    tool.name = "fli_payment"
    mgr._tools_cache["fli_search_flights"] = tool
    result = asyncio.run(mgr.aexecute_tool("flight_agent", "fli_search_flights", {}))
    assert not result["success"]
    tool.ainvoke.assert_not_awaited()
