import asyncio

READINESS_SECONDS = 2.0

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["Health"])


@router.api_route("/health", methods=["GET", "HEAD"])
async def get_health():
    """Basic liveness probe."""
    return {"status": "healthy", "service": "wayfarer-travel-ai"}


@router.api_route("/ready", methods=["GET", "HEAD"])
async def get_readiness(request: Request):
    from app.database.engine import verify
    from app.mcp.remote import remote_mcp_manager
    state = request.app.state
    try:
        if not state.ready or state.service.closed:
            raise RuntimeError()
        # One task per lifespan. A timed-out waiter cannot cancel the underlying check.
        if state.probe is None or state.probe.done():
            state.probe = asyncio.create_task(asyncio.to_thread(verify, state.service.engine))
            state.probe.add_done_callback(lambda f: None if f.cancelled() else f.exception())
        await asyncio.wait_for(asyncio.shield(state.probe), READINESS_SECONDS)
        if not state.ready or state.service.closed:
            raise RuntimeError()
    except Exception:
        return JSONResponse({"status":"unavailable"},status_code=503)
    info = remote_mcp_manager.check_health()
    from app.core.config import settings
    degraded = bool(settings.disabled_providers) or not info["enabled"] or not state.fli or not info["initialized"] or any(
        r["status"]!="connected" for r in info["providers"].values())
    return {"status":"ready","degraded":degraded}
