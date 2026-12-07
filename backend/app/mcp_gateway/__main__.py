"""Start the standalone gateway, with explicit opt-in to serving MCP."""

import os

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp

from ..services.mcp import mcp_secret
from .server import GatewaySettings, create_gateway
from .verifier import PrivateClerkVerifier


async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def disabled(_: Request) -> JSONResponse:
    return JSONResponse({"error": "gateway_disabled"}, status_code=503)


def create_from_environment() -> ASGIApp:
    if os.getenv("MCP_GATEWAY_ENABLED") != "1":
        return Starlette(routes=[Route("/healthz", health), Route("/readyz", disabled)])

    allowed_subjects = os.getenv("MCP_ALLOWED_SUBJECTS")
    settings = GatewaySettings(
        resource_url=os.environ["MCP_RESOURCE_URL"],
        clerk_issuer=os.environ["MCP_CLERK_ISSUER"],
        web_origin=os.environ["MCP_WEB_ORIGIN"],
        allowed_origins=tuple(os.getenv("MCP_ALLOWED_ORIGINS", "").split()),
        allowed_subjects=frozenset(allowed_subjects.split()) if allowed_subjects is not None else None,
    )
    write_key = None
    if os.getenv("MCP_WRITES_ENABLED") == "1":
        write_key = mcp_secret("MCP_IDEMPOTENCY_KEY")
        if write_key is None:
            raise ValueError("MCP writes require MCP_IDEMPOTENCY_KEY.")
    return create_gateway(
        settings,
        database_url=os.environ["MCP_DATABASE_URL"],
        cursor_signing_key=os.environ["MCP_CURSOR_SIGNING_KEY"],
        verifier=PrivateClerkVerifier(
            os.environ["MCP_INTERNAL_VERIFY_URL"],
            os.environ["MCP_INTERNAL_VERIFY_SECRET"],
            settings.resource_url,
        ),
        pat_digest_key=mcp_secret("MCP_TOKEN_DIGEST_KEY"),
        write_fingerprint_key=write_key,
    )


if __name__ == "__main__":
    uvicorn.run(
        create_from_environment(),
        host=os.getenv("MCP_BIND_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        access_log=False,
    )
