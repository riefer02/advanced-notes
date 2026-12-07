"""Session-only management of personal MCP access tokens and audit history."""

import os
import re
from typing import Annotated, Literal

from flask import Blueprint, g, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..auth import require_auth
from ..services.container import get_services
from ..services.mcp import NoteScope, mcp_allowed_subjects, mcp_secret, validate_resource
from ..services.storage.mcp import MCPAccountDeletedError, PersonalTokenLimitError
from ..services.storage.mcp_audit import MCP_AUDIT_PAGE_MAX, InvalidAuditCursorError
from ._helpers import api_error, api_error_from_exception

bp = Blueprint("mcp_tokens", __name__)
_PATH = "/integrations/tokens"
_TOKEN_ID = re.compile(r"[A-Za-z0-9_-]{22}", re.ASCII)


class IssueTokenRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    label: Annotated[str, Field(min_length=1, max_length=80)]
    scopes: Annotated[list[NoteScope], Field(min_length=1, max_length=4)] = ["notes:read"]
    expires_in_days: Literal[7, 30, 90] = 30

    @field_validator("label")
    @classmethod
    def plain_label(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("Use a printable label.")
        return value


class AuditQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=MCP_AUDIT_PAGE_MAX)] = 50
    cursor: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None


def _issuance_settings() -> tuple[str, str] | None:
    if os.getenv("MCP_TOKEN_ISSUANCE_ENABLED") != "1":
        return None
    resource = os.getenv("MCP_RESOURCE_URL")
    key = mcp_secret("MCP_TOKEN_DIGEST_KEY")
    if not resource or not key:
        return None
    validate_resource(resource)
    return resource, key


def _has_recent_session() -> bool:
    claims = g.user
    factor_age = claims.get("fva")
    origin = claims.get("azp")
    return (
        claims.get("v") == 2
        and isinstance(claims.get("sid"), str)
        and claims["sid"].startswith("sess_")
        and ("azp" not in claims or origin == os.getenv("FRONTEND_URL"))
        and isinstance(factor_age, list)
        and bool(factor_age)
        and type(factor_age[0]) is int
        and 0 <= factor_age[0] < 10
    )


@bp.get(_PATH)
@require_auth
def list_tokens():
    user_id = g.user_id
    try:
        settings = _issuance_settings() if user_id in mcp_allowed_subjects() else None
        tokens = get_services().storage.list_mcp_tokens(user_id)
        return (
            jsonify(
                {
                    "resource": settings[0] if settings else None,
                    "can_create": settings is not None,
                    "tokens": [token.model_dump(mode="json") for token in tokens],
                }
            ),
            200,
            {"Cache-Control": "no-store"},
        )
    except Exception as exc:
        return api_error_from_exception(exc)


@bp.get("/integrations/audit")
@require_auth
def list_audit_events():
    try:
        query = AuditQuery.model_validate(request.args.to_dict())
        page = get_services().storage.list_mcp_audit_events(
            g.user_id, limit=query.limit, cursor=query.cursor
        )
        return jsonify(page.model_dump(mode="json")), 200, {"Cache-Control": "no-store"}
    except (ValidationError, InvalidAuditCursorError):
        return api_error("Supply a valid audit cursor and a page size from 1 to 100.", 400)
    except Exception as exc:
        return api_error_from_exception(exc)


@bp.post(_PATH)
@require_auth
def issue_token():
    user_id = g.user_id
    try:
        settings = _issuance_settings()
        if settings is None:
            return api_error("Personal token issuance is disabled.", 503)
        if user_id not in mcp_allowed_subjects():
            return api_error("Personal token issuance is unavailable for this account.", 403)
        if not _has_recent_session():
            return (
                jsonify(
                    {
                        "clerk_error": {
                            "type": "forbidden",
                            "reason": "reverification-error",
                            "metadata": {
                                "reverification": {"level": "first_factor", "afterMinutes": 10}
                            },
                        }
                    }
                ),
                403,
                {"Cache-Control": "no-store"},
            )
        resource, key = settings
        data = IssueTokenRequest.model_validate(request.get_json(silent=True))
        info, secret = get_services().storage.create_mcp_token(
            user_id,
            label=data.label,
            scopes=list(dict.fromkeys(data.scopes)),
            expires_in_days=data.expires_in_days,
            resource=resource,
            digest_key=key,
        )
        return (
            jsonify({"token": info.model_dump(mode="json"), "secret": secret}),
            201,
            {"Cache-Control": "no-store"},
        )
    except ValidationError:
        return api_error("Supply a label, valid scopes, and a 7, 30, or 90 day expiry.", 400)
    except PersonalTokenLimitError:
        return api_error("Revoke an active token before creating another.", 409)
    except MCPAccountDeletedError:
        return api_error("This account cannot create personal tokens.", 403)
    except Exception as exc:
        return api_error_from_exception(exc)


@bp.delete(_PATH)
@bp.delete(f"{_PATH}/<token_id>")
@require_auth
def revoke_tokens(token_id: str | None = None):
    user_id = g.user_id
    if token_id is not None and not _TOKEN_ID.fullmatch(token_id):
        return api_error("Token not found.", 404)
    try:
        if not get_services().storage.revoke_mcp_tokens(user_id, token_id):
            return api_error("Token not found.", 404)
        return "", 204, {"Cache-Control": "no-store"}
    except Exception as exc:
        return api_error_from_exception(exc)
