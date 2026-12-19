import sys
import threading
from app.core import operations as ops
import os
import subprocess
import time
import requests
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

import asyncio
import logging
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from app.agents import CoordinatorAgent
from app.services.orchestration import Orchestrator
from app.api.security import Boundary, allowed_origins, error_response, router as session_router

from app.api.v1.router import api_v1_router
from app.api.v1.endpoints.health import router as health_router

_fli_proc: subprocess.Popen | None = None


_startup_lock = threading.Lock()


def _ensure_fli_running():
    from app.core.config import settings
    if not settings.provider_enabled("fli"):
        return False
    with _startup_lock:
        if _fli_proc and _fli_proc.poll() is None:
            return False
        return _start_child()


def _start_child():
    global _fli_proc
    health_url = os.getenv("FLI_HEALTH_URL", "http://127.0.0.1:8001/health")
    try:
        r = requests.get(health_url, timeout=1)
        if r.status_code == 200:
            logger.info("Fli Google Flights MCP server is already running on port 8001.")
            return True
    except Exception:
        pass

    logger.info("Starting local Fli Google Flights MCP server on port 8001...")
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        from app.core.child_env import fli_environment
        env = fli_environment(base_dir)
        _fli_proc = subprocess.Popen(
            [sys.executable, "-m", "app.mcp.servers.fli_server"],
            cwd=base_dir,
            env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        end = time.monotonic()+8
        while time.monotonic()<end:
            if _fli_proc.poll() is not None:
                _fli_proc = None
                return False
            try:
                r = requests.get(health_url, timeout=1)
                if r.status_code == 200:
                    logger.info("Fli MCP server started successfully on http://127.0.0.1:8001/mcp/")
                    return True
            except Exception:
                pass
            time.sleep(0.2)
    except Exception as e:
        logger.warning("Optional Fli unavailable")
    return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.mcp.remote import remote_mcp_manager

    # Legacy tool diagnostics include arguments and provider content. Only emit
    # allowlisted operational metadata in the HTTP process.
    logger.remove()
    logger.add(sys.stdout, format="{time} | {level} | {name}.{function}:{line}",
               level="WARNING", diagnose=False, backtrace=False,
               filter=lambda record: record["exception"] is None)
    for name in ("uvicorn.access", "httpx", "httpcore", "mcp", "openai", "groq"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    service = await asyncio.to_thread(app.state.service_factory)

    async def sweep():
        from app.database.engine import Unavailable
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(service.sweep)
            except Unavailable:
                logger.warning("Retention delayed")

    retention = asyncio.create_task(sweep())
    app.state.service = service
    app.state.probe = None
    try:
        app.state.fli = bool(await asyncio.to_thread(_ensure_fli_running))
        try:
            await asyncio.wait_for(remote_mcp_manager.initialize(),10)
        except Exception:
            ops.record("degraded")
        app.state.ready = True
        yield
    finally:
        app.state.ready = False
        retention.cancel()
        await asyncio.gather(retention, return_exceptions=True)
        if app.state.probe is not None:
            await asyncio.gather(app.state.probe, return_exceptions=True)
        await asyncio.to_thread(service.close)
        await remote_mcp_manager.close()
        global _fli_proc
        if _fli_proc:
            if _fli_proc.poll() is None:
                _fli_proc.terminate()
            try:
                await asyncio.to_thread(_fli_proc.wait, timeout=3)
            except subprocess.TimeoutExpired:
                _fli_proc.kill()
                await asyncio.to_thread(_fli_proc.wait,timeout=3)
            _fli_proc = None


app = FastAPI(
    title="Wayfarer AI Travel Agent API",
    description="Production-grade AI Travel Agent orchestrating LangGraph StateGraph, HasData Hotels MCP, and flight/places services.",
    version="2.1.0",
    lifespan=lifespan,
)

app.state.service_factory = lambda: Orchestrator(CoordinatorAgent())
app.add_middleware(Boundary)
app.add_middleware(
    CORSMiddleware, allow_origins=allowed_origins(), allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Request-ID"],
)
app.include_router(session_router, prefix="/api/v1")

# Top-level health routes (/health, /ready)
app.include_router(health_router)

# Root status route (supports both GET and HEAD for cloud health probes)
@app.api_route("/", methods=["GET", "HEAD"])
def root():
    return {
        "status": "online",
        "service": "Wayfarer AI Travel Agent API",
        "version": "2.1.0",
        "docs": "/docs",
        "health": "/health",
    }

# Mount API v1 Routes (/api/v1/...)
app.include_router(api_v1_router)


@app.exception_handler(HTTPException)
@app.exception_handler(RequestValidationError)
async def public_error(request: Request, exc: Exception):
    status = exc.status_code if isinstance(exc, HTTPException) else 422
    return error_response(status, request.state.request_id)
