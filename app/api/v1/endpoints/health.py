from fastapi import APIRouter

router = APIRouter(tags=["Health"])


@router.api_route("/health", methods=["GET", "HEAD"])
def get_health():
    """Basic liveness probe."""
    return {"status": "healthy", "service": "wayfarer-travel-ai"}


@router.api_route("/ready", methods=["GET", "HEAD"])
async def get_readiness():
    return {"status": "ready"}
