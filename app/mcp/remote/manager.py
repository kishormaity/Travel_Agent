from app.core import operations as ops
from app.core import flight_verification as verification
from app.core.provider_limits import record_denial
"""
Remote Hosted MCP Client Manager.
Uses MultiServerMCPClient from langchain-mcp-adapters to connect to remote hosted
MCP servers (MAQAMI Travel and TicketLens Experiences) using Streamable HTTP.
"""

import asyncio
import time
from typing import Any, Dict, List, Optional
from loguru import logger
from langchain_core.tools import BaseTool

from app.core.config import settings
from app.mcp.remote.permissions import (
    is_remote_tool_permitted,
    ALIASES,
)


class RemoteMCPClientManager:
    """
    Centralized manager for third-party hosted remote MCP servers.
    Handles startup discovery, tool caching, permission enforcement, and security guardrails.
    """

    _instance: Optional["RemoteMCPClientManager"] = None

    def __new__(cls) -> "RemoteMCPClientManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_state()
        return cls._instance

    def _init_state(self) -> None:
        self._client: Any = None
        self._tools_cache: Dict[str, BaseTool] = {}
        self._initialized: bool = False
        import threading
        self._provider_status = {}
        self._gate = threading.Lock()
        self._loop = self._thread = self._discovery = None
        self._refresh = 0.0

    def _submit(self, factory):
        """One loop owns async transport work for sync callers and lifespan discovery."""
        import threading
        with self._gate:
            if not self._loop:
                loop = asyncio.new_event_loop()
                def serve():
                    asyncio.set_event_loop(loop)
                    try:
                        loop.run_forever()
                    finally:
                        pending = asyncio.all_tasks(loop)
                        for task in pending:
                            task.cancel()
                        if pending:
                            loop.run_until_complete(asyncio.wait(pending,timeout=1))
                        loop.run_until_complete(loop.shutdown_asyncgens())
                        loop.close()
                self._loop = loop
                self._thread = threading.Thread(target=serve,daemon=True,name="wayfarer-mcp")
                self._thread.start()
            if self._thread is threading.current_thread():
                raise RuntimeError("Use async MCP calls on the owner loop")
            return asyncio.run_coroutine_threadsafe(factory(),self._loop)

    def _build_client(self):
        """Build MultiServerMCPClient configured with remote connections."""
        if not settings.remote_mcp_enabled:
            logger.info("Remote MCP integration is disabled via REMOTE_MCP_ENABLED=false")
            return None

        from langchain_mcp_adapters.client import MultiServerMCPClient

        connections: Dict[str, Any] = {}

        # 1. MAQAMI Travel Connection
        if settings.maqami_mcp_url:
            headers = {"Accept": "application/json, text/event-stream"}
            if settings.maqami_mcp_api_key:
                headers["Authorization"] = f"Bearer {settings.maqami_mcp_api_key}"
            connections["maqami"] = {
                "transport": "streamable_http",
                "url": settings.maqami_mcp_url,
                "headers": headers,
                "timeout": settings.remote_mcp_timeout,
            }

        # 2. TicketLens Experiences Connection
        if settings.ticketlens_mcp_url:
            headers = {"Accept": "application/json, text/event-stream"}
            if settings.ticketlens_mcp_api_key:
                headers["Authorization"] = f"Bearer {settings.ticketlens_mcp_api_key}"
            connections["ticketlens"] = {
                "transport": "streamable_http",
                "url": settings.ticketlens_mcp_url,
                "headers": headers,
                "timeout": settings.remote_mcp_timeout,
            }

        # =====================================================================
        # FLIGHT MCP PROVIDER (OctoTrip as sole flight MCP provider)
        # =====================================================================
        if settings.fli_mcp_url:
            connections["fli"] = {
                "transport": "streamable_http",
                "url": settings.fli_mcp_url,
                "headers": {
                    "Accept": "application/json, text/event-stream",
                },
                "timeout": settings.remote_mcp_timeout,
            }

        if settings.octotrip_mcp_url:
            connections["flight_octotrip"] = {
                "transport": "streamable_http",
                "url": settings.octotrip_mcp_url,
                "headers": {
                    "Accept": "application/json, text/event-stream",
                    "User-Agent": "Claude/0.7.0",
                },
                "timeout": settings.remote_mcp_timeout,
            }

        # =====================================================================
        # ACCOMMODATION MCP PROVIDER (OBO Travel as sole accommodation MCP provider)
        # =====================================================================
        if settings.obo_mcp_url:
            obo_headers = {
                "Accept": "application/json, text/event-stream",
                "User-Agent": "Claude/0.7.0",
            }
            if settings.obo_api_key:
                obo_headers["X-OBO-Key"] = settings.obo_api_key
            connections["obo"] = {
                "transport": "streamable_http",
                "url": settings.obo_mcp_url,
                "headers": obo_headers,
                "timeout": settings.remote_mcp_timeout,
            }

        # =====================================================================
        # HASDATA MCP PROVIDER (Google Hotels, Google Maps, Google Flights)
        # =====================================================================
        if settings.hasdata_mcp_url:
            hasdata_headers = {
                "Accept": "application/json, text/event-stream",
                "User-Agent": "Claude/0.7.0",
            }
            if settings.hasdata_api_key:
                hasdata_headers["x-api-key"] = settings.hasdata_api_key
            connections["hasdata"] = {
                "transport": "streamable_http",
                "url": settings.hasdata_mcp_url,
                "headers": hasdata_headers,
                "timeout": settings.remote_mcp_timeout,
            }

        # =====================================================================
        # APIFY MCP PROVIDER (City Tourism Attractions Finder - Primary)
        # =====================================================================
        if settings.apify_mcp_url:
            apify_headers = {
                "Accept": "application/json, text/event-stream",
                "User-Agent": "Claude/0.7.0",
            }
            if settings.clean_apify_token:
                apify_headers["Authorization"] = f"Bearer {settings.clean_apify_token}"
            connections["apify"] = {
                "transport": "streamable_http",
                "url": settings.apify_mcp_url,
                "headers": apify_headers,
                "timeout": 20.0,
            }

        if verification.MODE:
            if "fli" in connections:
                if settings.fli_mcp_url != "http://127.0.0.1:8001/mcp/":
                    raise ValueError("Bounded verification requires the local Fli child")
                connections["fli"]["httpx_client_factory"] = verification.local_client
            if "flight_octotrip" in connections:
                connections["flight_octotrip"]["httpx_client_factory"] = verification.fallback_client
        logger.info(f"Configuring MultiServerMCPClient with servers: {list(connections.keys())}")
        connections = {n:c for n,c in connections.items() if settings.provider_enabled(n)}
        for conn in connections.values():
            conn["timeout"] = min(20.0,conn["timeout"])
            conn["sse_read_timeout"] = conn["timeout"]
        return MultiServerMCPClient(connections, tool_name_prefix=True)

    async def initialize(self):
        await asyncio.wrap_future(self._submit(self._ensure))

    async def _ensure(self):
        if self._initialized and time.monotonic() < self._refresh:
            return
        if self._discovery is None:
            self._discovery = asyncio.Lock()
        async with self._discovery:
            if self._initialized and time.monotonic() < self._refresh:
                return
            try:
                client = self._build_client()
            except Exception:
                self._provider_status = {"configuration":{"status":"degraded","tools_count":0}}
                self._refresh = time.monotonic()+30
                self._initialized = True
                self._tools_cache = {}
                ops.record("degraded")
                return

            from app.core.provider_limits import limits
            skipped = set()

            async def discover(name):
                provider = name.removeprefix("flight_")
                if not settings.provider_enabled(name):
                    skipped.add(name)
                    return name, []
                try:
                    if verification.MODE == "fli" and provider == "octotrip":
                        skipped.add(name)
                        return name, []
                    # Optional discovery must not stop an active plan for a missing rule.
                    if limits.production and provider not in limits.config:
                        skipped.add(name)
                        return name, []
                    limits.reserve(provider)
                    cap = ops.remaining(8)
                    return name,await asyncio.wait_for(client.get_tools(server_name=name),cap)
                except Exception as error:
                    if getattr(error,"status_code",None)==429 or getattr(getattr(error,"response",None),"status_code",None)==429:
                        record_denial("upstream_429", provider)
                    return name,[]

            results = await asyncio.gather(*(discover(n) for n in client.connections)) if client else []
            cache, duplicates, status = {},set(),{}
            for name, tools in results:
                status[name] = dict(status="connected" if tools else "degraded",tools_count=len(tools))
                for tool in tools:
                    if not tool.name.startswith(name+"_") or tool.name in duplicates:
                        continue
                    if tool.name in cache:
                        duplicates.add(tool.name)
                        del cache[tool.name]
                    else:
                        cache[tool.name] = tool
            degraded = any(not t for _,t in results)
            if degraded:
                ops.record("degraded")
            self._provider_status, self._tools_cache, self._client = status,cache,client
            # A policy omission cannot recover by rediscovering every other server.
            retry = any(not tools and name not in skipped for name, tools in results)
            self._refresh = time.monotonic()+(30 if retry else 600)
            self._initialized = True

    def ensure_initialized(self):
        if self._initialized and (not self._refresh or time.monotonic()<self._refresh):
            return
        cap = ops.remaining(9)
        future = self._submit(self._ensure)
        try:
            future.result(timeout=cap)
        except TimeoutError:
            future.cancel()
            raise

    def get_tools_for_agent(self, agent_name: str) -> List[BaseTool]:
        """Returns the subset of cached remote MCP tools permitted for a specific agent."""
        self.ensure_initialized()
        if not self._tools_cache:
            return []

        permitted_tools = []
        for tool_name, tool_obj in self._tools_cache.items():
            if settings.provider_enabled(tool_name) and is_remote_tool_permitted(agent_name, tool_name):
                permitted_tools.append(tool_obj)
        return permitted_tools

    async def aexecute_tool(
        self,
        agent_name: str,
        tool_name: str,
        arguments: Dict[str, Any],
        user_confirmed: bool = False,
    ) -> Dict[str, Any]:
        """Resolve and authorize one registered read-only operation. Confirmation grants no rights."""
        denied = {"success": False, "error": "Operation denied", "security_violation": True}
        candidates = (tool_name, *ALIASES.get(tool_name, ()))
        matches = [(key, self._tools_cache[key]) for key in candidates if key in self._tools_cache]
        if not matches and is_remote_tool_permitted(agent_name, tool_name):
            from app.core.provider_limits import limits
            name = "fli" if tool_name in ("search_flights","search_dates") else tool_name.removeprefix("flight_").split("_")[0]
            if limits.production and name not in limits.config and settings.provider_enabled(name):
                record_denial("missing_rule", name)
                return {"success":False,"error":"Provider unavailable","code":"rate_limit"}
        if len(matches) != 1:
            return denied
        canonical, tool = matches[0]
        if not settings.provider_enabled(canonical) or not settings.provider_enabled(tool_name):
            return {"success":False,"error":"Provider disabled"}
        if (getattr(tool, "name", canonical) != canonical
                or not is_remote_tool_permitted(agent_name, canonical)
                or not is_remote_tool_permitted(agent_name, tool_name)):
            return denied

        try:
            import json
            from jsonschema import validators
            from referencing import Registry

            if not isinstance(arguments, dict) or len(json.dumps(arguments, allow_nan=False)) > 16384:
                return denied
            schema = tool.args_schema
            if isinstance(schema, dict):
                # An empty registry prevents remote schema resolution.
                validator = validators.validator_for(schema)
                validator.check_schema(schema)
                validator(schema, registry=Registry()).validate(arguments)
            else:
                schema.model_validate(arguments, strict=True)
        except Exception:
            return {"success": False, "error": "Invalid operation arguments"}

        bounded_fli = verification.MODE and canonical in ("search_flights", "fli_search_flights")
        provider = "fli" if canonical in ("search_flights","search_dates") else canonical.removeprefix("flight_").split("_")[0]
        t0 = time.monotonic()
        try:
            cap = ops.remaining(settings.remote_mcp_timeout)
            from app.core.provider_limits import limits
            verification.reserve_search(provider, canonical, arguments)
            limits.reserve(provider)
            ops.attempts.charge("travel")
            result = await asyncio.wait_for(tool.ainvoke(arguments),cap)
            if bounded_fli:
                from app.agents.flight.normalizer import extract_raw_json
                verification.record_result(extract_raw_json(result))
            duration_ms = (time.monotonic() - t0) * 1000.0
            logger.info(f"[{agent_name}] Remote MCP tool '{tool_name}' completed in {duration_ms:.2f}ms")
            return {"success": True, "data": result, "execution_duration_ms": duration_ms}
        except ops.QuotaExceeded:
            return {"success":False,"error":"Usage limit reached","code":"rate_limit"}
        except TimeoutError:
            if bounded_fli:
                verification.record_attempts("timeout", None)
            ops.record("mcp_timeout")
            return {"success":False,"error":"Remote operation timed out","code":"timeout","retryable":True}
        except Exception as e:
            if bounded_fli:
                verification.record_attempts("transport_failure", None)
            if getattr(e,"status_code",None)==429 or getattr(getattr(e,"response",None),"status_code",None)==429:
                record_denial("upstream_429", provider)
                return {"success":False,"code":"rate_limit","error":"Usage limit reached"}
            duration_ms = (time.monotonic() - t0) * 1000.0
            logger.error(f"[{agent_name}] Remote MCP tool '{tool_name}' execution error after {duration_ms:.2f}ms")
            return {"success": False, "error": "Remote operation failed", "execution_duration_ms": duration_ms}

    def execute_tool(
        self,
        agent_name: str,
        tool_name: str,
        arguments: Dict[str, Any],
        user_confirmed: bool = False,
    ) -> Dict[str, Any]:
        if not settings.provider_enabled(tool_name):
            return {"success":False,"error":"Provider disabled"}
        try:
            self.ensure_initialized()
            cap = ops.remaining(settings.remote_mcp_timeout)
            future = self._submit(lambda:self.aexecute_tool(agent_name,tool_name,arguments,user_confirmed))
            try:
                return future.result(timeout=cap)
            except TimeoutError:
                future.cancel()
                raise
        except ops.QuotaExceeded:
            return {"success":False,"error":"Usage limit reached","code":"rate_limit"}
        except TimeoutError:
            ops.record("mcp_timeout")
            return {"success":False,"error":"Remote operation timed out","code":"timeout","retryable":True}
        except Exception:
            return {"success":False,"error":"Remote operation failed"}

    def check_health(self) -> Dict[str, Any]:
        """Health status check of remote hosted MCP providers."""
        return {
            "enabled": settings.remote_mcp_enabled,
            "initialized": self._initialized,
            "total_remote_tools": len(self._tools_cache),
            "providers": self._provider_status,
        }

    async def close(self) -> None:
        """Teardown sessions cleanly."""
        with self._gate:
            loop,thread = self._loop,self._thread
            self._loop = self._thread = self._discovery = None
        if loop:
            loop.call_soon_threadsafe(loop.stop)
            await asyncio.to_thread(thread.join,3)
            if thread.is_alive():
                ops.record("mcp_shutdown_timeout")
        self._provider_status = {}
        self._refresh = 0.0
        self._tools_cache.clear()
        self._client = None
        self._initialized = False


# Centralized singleton instance
remote_mcp_manager = RemoteMCPClientManager()
