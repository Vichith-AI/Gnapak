"""Local-only stand-in for the deployment guide's single-domain tunnel routes.

Run only with an isolated local stack. This is a validation helper, not a production proxy.
API/MCP/console must already listen on the configured loopback ports.
"""

import argparse
from contextlib import asynccontextmanager

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route


def create_app(api_port: int, mcp_port: int, web_port: int) -> Starlette:
    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
            app.state.client = client
            yield

    async def proxy(request: Request):
        path = request.url.path
        if path == "/health" or path.startswith("/v1/"):
            port = api_port
        elif path.startswith(("/mcp", "/.well-known")):
            port = mcp_port
        else:
            port = web_port
        url = f"http://127.0.0.1:{port}{path}"
        if request.url.query:
            url += "?" + request.url.query
        # Preserve the public Host and Origin for MCP's normal transport checks.
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("connection", "content-length")}
        client = request.app.state.client
        try:
            response = await client.send(
                client.build_request(request.method, url, headers=headers, content=await request.body()),
                stream=True,
            )
        except httpx.HTTPError:
            return JSONResponse({"error": "Local upstream unavailable"}, status_code=503)
        result = StreamingResponse(
            response.aiter_raw(), status_code=response.status_code,
            background=BackgroundTask(response.aclose),
        )
        result.raw_headers = [
            (name, value) for name, value in response.headers.raw
            if name.lower() not in (b"transfer-encoding", b"connection")
        ]
        return result

    return Starlette(
        routes=[Route("/{path:path}", proxy, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])],
        lifespan=lifespan,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3111)
    parser.add_argument("--api-port", type=int, default=8110)
    parser.add_argument("--mcp-port", type=int, default=8111)
    parser.add_argument("--web-port", type=int, default=3110)
    args = parser.parse_args()
    ports = (args.port, args.api_port, args.mcp_port, args.web_port)
    if len(set(ports)) != 4 or any(not 1 <= port <= 65535 for port in ports):
        parser.error("Use four distinct ports between 1 and 65535")
    uvicorn.run(create_app(args.api_port, args.mcp_port, args.web_port), host="127.0.0.1", port=args.port)
