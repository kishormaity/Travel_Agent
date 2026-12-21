"""Exercise the real Fli search stack down to the offline HTTP boundary."""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from curl_cffi.requests import Response
from curl_cffi.requests.exceptions import Timeout

from app.agents.flight.agent import FlightAgent, remote_mcp_manager
from app.core import flight_verification as policy, operations as ops
from app.core.child_env import fli_environment
from app.core.provider_limits import usage
from fli.search.client import Client, SingleFetch
from fli.search.exceptions import SearchHTTPError


EMPTY = b"AF_initDataCallback({key: 'ds:1', data:[null,null,[[]],[[]]], sideChannel:{}});"


@pytest.fixture
def plan(monkeypatch):
    monkeypatch.setattr(policy, "denied", Event())
    monkeypatch.setattr(policy, "throttled", Event())
    monkeypatch.setattr(policy, "MODE", "fli")
    monkeypatch.setenv("WAYFARER_FLIGHT_VERIFICATION", "fli")
    monkeypatch.setenv("FASTMCP_CHECK_FOR_UPDATES", "off")
    counter = usage.set({"calls": 0})
    flag = ops.quota_event.set(Event())
    try:
        yield usage.get()
    finally:
        ops.quota_event.reset(flag)
        usage.reset(counter)


def response(status, body=b"PRIVATE"):
    if status == "timeout":
        raise Timeout("PRIVATE")
    result = Response()
    result.status_code = status
    result.ok = status == 200
    result.content = body
    result.reason = "PRIVATE"
    return result


@pytest.mark.parametrize("sequence,kind", [
    ([200], "empty"),
    ([403] * 3, "access_denied"),
    ([429] * 3, "quota"),
    ([503] * 3, "provider_failure"),
    (["timeout"] * 3, "timeout"),
    ([200] * 3, "provider_failure"),
    ([503, 503, 200] * 3, "provider_failure"),
    ([302], "redirect_blocked"),
    pytest.param([401] * 3, "access_denied", id="http-401-access-denied"),
])
def test_single_fetch(plan, monkeypatch, sequence, kind, caplog):
    from fastmcp.server import dependencies
    from fli.mcp.server import FlightSearchParams, _execute_flight_search

    calls = []
    def get(url, **kwargs):
        calls.append(kwargs)
        return response(sequence[len(calls) - 1], EMPTY if kind == "empty" else b"PRIVATE")

    monkeypatch.setattr(Client, "_session", lambda self: SimpleNamespace(get=get))
    monkeypatch.setattr(dependencies, "get_http_headers",
                        lambda: {"x-wayfarer-deadline": str(time.monotonic() + 5)})
    args = FlightSearchParams(origin="DEL", destination="BLR", departure_date="2027-03-04",
                              passengers=1, cabin_class="ECONOMY", currency="INR")
    result = _execute_flight_search(args)
    assert len(calls) == result["upstream_attempts"] == 1
    assert calls[0]["allow_redirects"] is False and 0 < calls[0]["timeout"] <= 5
    assert result["success"] == (kind == "empty")
    assert result["flights"] == []
    if kind != "empty":
        assert result["retryable"] is False
    policy.record_result(result)
    assert "upstream_attempts=1 outcome=" + kind in caplog.text
    assert "PRIVATE" not in caplog.text + str(result)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_regular_client_stops_denials(status, monkeypatch):
    get = Mock(return_value=response(status))
    monkeypatch.setattr(Client, "_session", lambda self: SimpleNamespace(get=get))
    with pytest.raises(SearchHTTPError) as exc:
        Client().get("https://example.invalid")
    assert exc.value.status_code == status
    get.assert_called_once()


def test_shared_budget_under_contention(plan):
    def reserve(_):
        token = usage.set(plan)
        try:
            policy.reserve_search("fli", "fli_search_flights", {})
            return True
        except ops.QuotaExceeded:
            return False
        finally:
            usage.reset(token)

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(reserve, range(40))) == 1


def test_child_deadline_and_concurrent_budget(plan):
    from fli.search.exceptions import SearchTimeoutError
    client = Client()
    get = Mock(return_value=response(200))
    client._session = lambda: SimpleNamespace(get=get)
    with pytest.raises(SearchTimeoutError):
        SingleFetch(client, time.monotonic() - 1).get("unused")
    get.assert_not_called()
    fetch = SingleFetch(client, time.monotonic() + 5)

    def dispatch(_):
        try:
            fetch.get("unused")
            return True
        except SearchHTTPError as exc:
            assert exc.status_code == 429
            return False

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(dispatch, range(40))) == 1
    get.assert_called_once()


@pytest.mark.asyncio
async def test_dispatch_budget_and_fallback(plan, monkeypatch):
    monkeypatch.setattr(policy, "MODE", "fli+octotrip")
    for name in ("fli_search_flights", "flight_octotrip_search"):
        result = {"success": True, "flights": [], "upstream_attempts": 1}
        tool = SimpleNamespace(name=name, args_schema={}, ainvoke=AsyncMock(return_value=result))
        remote_mcp_manager._tools_cache[name] = tool
        assert (await remote_mcp_manager.aexecute_tool("flight_agent", name, {}))["success"]
        tool.ainvoke.assert_awaited_once()
    assert plan["calls"] == 2
    result = await remote_mcp_manager.aexecute_tool("flight_agent", "search_flights", {})
    assert result["code"] == "rate_limit" and ops.quota_event.get().is_set()
    assert plan["calls"] == 2


@pytest.mark.parametrize("status,mode,expected", [
    (401, "fli+octotrip", "access_denied"),
    (403, "fli+octotrip", "access_denied"),
    (429, "fli+octotrip", "quota"),
    (503, "fli", "provider_failure"),
    (503, "fli+octotrip", "fallback"),
    (200, "fli+octotrip", "empty"),
])
def test_fallback_policy(plan, monkeypatch, status, mode, expected):
    monkeypatch.setattr(policy, "MODE", mode)
    monkeypatch.setattr(remote_mcp_manager, "_tools_cache", {"fli_search_flights": object()})
    invoke = Mock(side_effect=[
        {"success": True, "data": {"success": status == 200, "http_status": status, "flights": []}},
        {"success": True, "data": {"results": []}},
    ])
    monkeypatch.setattr(remote_mcp_manager, "execute_tool", invoke)
    def run():
        return FlightAgent().execute("DEL", "BLR", "2027-03-04")
    if expected == "quota":
        with pytest.raises(ops.QuotaExceeded):
            run()
        assert ops.quota_event.get().is_set()
    else:
        result = run()
        if expected in ("empty", "fallback"):
            assert result.success and result.data["status"] == "NOT_FOUND"
            assert result.data["provider"] == ("fli" if expected == "empty" else "flight_octotrip")
        else:
            assert not result.success and result.error == expected
    dispatched = [call.kwargs["tool_name"] for call in invoke.call_args_list]
    assert dispatched == ["fli_search_flights"] + (["flight_octotrip_search"] if expected == "fallback" else [])


def test_no_permit_for_unapproved_search(plan):
    assert fli_environment(".")["WAYFARER_FLIGHT_VERIFICATION"] == "fli"
    with pytest.raises(ops.QuotaExceeded):
        policy.reserve_search("octotrip", "flight_octotrip_search", {})
    assert not plan.get("flight_searches")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_mcp_denial_during_discovery_blocks_fallback(plan, monkeypatch, status):
    monkeypatch.setattr(policy, "MODE", "fli+octotrip")
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    async with policy.local_client(transport=transport) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await client.get("http://127.0.0.1:8001/mcp/")
    assert policy.denied.is_set()
    invoke = Mock()
    monkeypatch.setattr(remote_mcp_manager, "execute_tool", invoke)
    result = FlightAgent().execute("DEL", "BLR", "2027-03-04")
    assert not result.success and result.error == "access_denied"
    assert not ops.quota_event.get().is_set()
    invoke.assert_not_called()


def test_replan_cannot_replenish_permit(plan):
    from app.agents.coordinator_agent import prepare_replan
    policy.reserve_search("fli", "fli_search_flights", {})
    updated = prepare_replan({"replan_count": 0, "validation_result": SimpleNamespace(valid=True)})
    assert updated["replan_count"] == 1
    with pytest.raises(ops.QuotaExceeded):
        policy.reserve_search("fli", "search_flights", {})


@pytest.mark.asyncio
async def test_startup_throttle_survives_new_plan(plan, monkeypatch):
    monkeypatch.setattr(policy, "MODE", "fli+octotrip")
    transport = httpx.MockTransport(lambda request: httpx.Response(429))
    old = ops.quota_event.set(None)
    try:
        async with policy.local_client(transport=transport) as client:
            with pytest.raises(ops.QuotaExceeded):
                await client.get("http://127.0.0.1:8001/mcp/")
    finally:
        ops.quota_event.reset(old)
    invoke = Mock()
    monkeypatch.setattr(remote_mcp_manager, "execute_tool", invoke)
    with pytest.raises(ops.QuotaExceeded):
        FlightAgent().execute("DEL", "BLR", "2027-03-04")
    assert ops.quota_event.get().is_set()
    invoke.assert_not_called()


@pytest.mark.asyncio
async def test_loopback_mcp_deadline_and_replay(plan, monkeypatch):
    from app.mcp.servers.fli_server import create_app
    server = create_app(stateless_http=True, json_response=True)
    get = Mock(return_value=response(200, EMPTY))
    monkeypatch.setattr(Client, "_session", lambda self: SimpleNamespace(get=get))
    args = {"origin": "DEL", "destination": "BLR", "departure_date": "2027-03-04"}
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "search_flights", "arguments": args}}
    policy.reserve_search("fli", "fli_search_flights", args)
    async with server.router.lifespan_context(server), policy.local_client(
        base_url="http://127.0.0.1:8001", transport=httpx.ASGITransport(app=server),
        headers={"Accept": "application/json, text/event-stream"},
    ) as client:
        init = await client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "offline", "version": "1"}}})
        assert init.status_code == 200
        result = await client.post("/mcp/", json=call)
        payload = result.json()["result"]["structuredContent"]
        assert payload["success"] and payload["upstream_attempts"] == 1
        with pytest.raises(ops.QuotaExceeded):
            await client.post("/mcp/", json=call)
    get.assert_called_once()


@pytest.mark.asyncio
async def test_octotrip_message_limit_and_pacing(plan, monkeypatch):
    monkeypatch.setattr(policy, "MODE", "fli+octotrip")
    monkeypatch.setattr(policy, "_next_message", 0.0)
    clock = [0.0]
    async def advance(seconds):
        clock[0] += seconds
    monkeypatch.setattr(policy, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(policy, "asyncio", SimpleNamespace(sleep=advance))
    sent = []
    def respond(request):
        sent.append(clock[0])
        return httpx.Response(200)
    async with policy.fallback_client(transport=httpx.MockTransport(respond)) as client:
        for _ in range(5):
            await client.get("https://example.invalid")
        with pytest.raises(ops.QuotaExceeded):
            await client.get("https://example.invalid")
    assert sent == pytest.approx([0, 1.1, 2.2, 3.3, 4.4])


@pytest.mark.asyncio
async def test_multiple_sessions_cannot_reset_fallback_budget(plan, monkeypatch):
    monkeypatch.setattr(policy, "MODE", "fli+octotrip")
    monkeypatch.setattr(policy, "_pace", AsyncMock())
    sent = Mock(return_value=httpx.Response(200))
    for _ in range(2):
        async with policy.fallback_client(transport=httpx.MockTransport(sent)) as client:
            for _ in range(5):
                await client.get("https://example.invalid")
    async with policy.fallback_client(transport=httpx.MockTransport(sent)) as client:
        with pytest.raises(ops.QuotaExceeded):
            await client.get("https://example.invalid")
    assert sent.call_count == 10


def test_missing_accounting_fails_closed(plan):
    with pytest.raises(ops.QuotaExceeded):
        policy.record_result({"success": True, "flights": []})
    assert ops.quota_event.get().is_set()


def test_agent_timeout_distinct_from_empty(plan, monkeypatch):
    monkeypatch.setattr(remote_mcp_manager, "_tools_cache", {"fli_search_flights": object()})
    invoke = Mock(return_value={"success": True, "data": {"success": False, "error_type": "timeout"}})
    monkeypatch.setattr(remote_mcp_manager, "execute_tool", invoke)
    result = FlightAgent().execute("DEL", "BLR", "2027-03-04")
    assert not result.success and result.error == "timeout"
    invoke.assert_called_once()
