"""Start the standalone gateway, with explicit opt-in to serving MCP."""


import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp

from ..config import Config
from ..services.mcp import mcp_allowed_subjects, mcp_secret
from .server import GatewaySettings, create_gateway
from .verifier import PrivateClerkVerifier


async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def disabled(_: Request) -> JSONResponse:
    return JSONResponse({"error": "gateway_disabled"}, status_code=503)


def create_from_environment() -> ASGIApp:
    if not Config.mcp_gateway_enabled():
        return Starlette(routes=[Route("/healthz", health), Route("/readyz", disabled)])

    settings = GatewaySettings(
        resource_url=Config.mcp_resource_url(),
        clerk_issuer=Config.mcp_clerk_issuer(),
        web_origin=Config.mcp_web_origin(),
        allowed_origins=Config.mcp_allowed_origins(),
        allowed_subjects=mcp_allowed_subjects(),
        requests_per_second=Config.mcp_requests_per_second(),
        requests_per_burst=Config.mcp_requests_per_burst(),
        global_requests_per_second=Config.mcp_global_requests_per_second(),
        global_requests_per_burst=Config.mcp_global_requests_per_burst(),
    )
    write_key = None
    if Config.mcp_writes_enabled():
        write_key = mcp_secret("MCP_IDEMPOTENCY_KEY")
        if write_key is None:
            raise ValueError("MCP writes require MCP_IDEMPOTENCY_KEY.")
    return create_gateway(
        settings,
        database_url=Config.mcp_database_url(),
        cursor_signing_key=Config.mcp_cursor_signing_key(),
        verifier=PrivateClerkVerifier(
            Config.mcp_internal_verify_url(),
            Config.mcp_internal_verify_secret(),
            settings.resource_url,
        ),
        pat_digest_key=mcp_secret("MCP_TOKEN_DIGEST_KEY"),
        write_fingerprint_key=write_key,
    )


if __name__ == "__main__":
    uvicorn.run(
        create_from_environment(),
        host=Config.mcp_bind_host(),
        port=Config.mcp_port(),
        forwarded_allow_ips=Config.forwarded_allow_ips(),
        access_log=False,
    )
