import asyncio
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
