import sys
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


def _ensure_fli_running():
    global _fli_proc
    health_url = os.getenv("FLI_HEALTH_URL", "http://127.0.0.1:8001/health")
    try:
        r = requests.get(health_url, timeout=1)
        if r.status_code == 200:
            logger.info("Fli Google Flights MCP server is already running on port 8001.")
            return
    except Exception:
        pass

    logger.info("Starting local Fli Google Flights MCP server on port 8001...")
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ)
        env.pop("WAYFARER_SESSION_SECRET", None)
        env["PYTHONPATH"] = f"{base_dir}{os.pathsep}{env.get('PYTHONPATH', '')}"
        _fli_proc = subprocess.Popen(
            [sys.executable, "-m", "app.mcp.servers.fli_server"],
            cwd=base_dir,
            env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            try:
                r = requests.get(health_url, timeout=1)
                if r.status_code == 200:
                    logger.info("Fli MCP server started successfully on http://127.0.0.1:8001/mcp/")
                    break
            except Exception:
                time.sleep(0.3)
    except Exception as e:
        logger.warning(f"Could not auto-start Fli MCP server: {e}")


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
    try:
        await asyncio.to_thread(_ensure_fli_running)
        await remote_mcp_manager.initialize()
        yield
    finally:
        retention.cancel()
        await asyncio.gather(retention, return_exceptions=True)
        await asyncio.to_thread(service.close)
        await remote_mcp_manager.close()
        global _fli_proc
        if _fli_proc:
            _fli_proc.terminate()
            try:
                await asyncio.to_thread(_fli_proc.wait, timeout=3)
            except subprocess.TimeoutExpired:
                _fli_proc.kill()
                await asyncio.to_thread(_fli_proc.wait)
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
