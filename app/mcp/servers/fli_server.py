import os
import uvicorn
from fli.mcp.server import mcp

class SingleFetchMarker:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def mark(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"x-wayfarer-single-fetch", b"1"))
            await send(message)
        await self.app(scope, receive, mark)



def create_app(**kwargs):
    if not os.getenv("WAYFARER_FLIGHT_VERIFICATION"):
        return mcp.http_app(**kwargs)
    # Match the existing loopback URL exactly. No slash redirect in verification.
    server = mcp.http_app(path="/mcp/", **kwargs)
    server.add_middleware(SingleFetchMarker)
    return server


app = create_app()

def run_server(host: str | None = None, port: int | None = None) -> None:
    server_host = host or os.getenv("FLI_HOST", "127.0.0.1")
    server_port = port or int(os.getenv("FLI_PORT", "8001"))
    print(f"Starting Fli Google Flights MCP Server on http://{server_host}:{server_port}/mcp/ ...")
    uvicorn.run(app, host=server_host, port=server_port, log_level="info")

if __name__ == "__main__":
    run_server()
