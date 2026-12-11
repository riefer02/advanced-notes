"""Contract test: every API route is authenticated unless explicitly allowlisted.

Rule 16 of the agent-native lint playbook. Review cannot see a *missing*
decorator, so it is asserted here: enumerate `app.url_map`, resolve each view
function, and require the `__chisos_auth__` marker that `require_auth` sets.

Adding a public endpoint is a deliberate act: add it to PUBLIC_ENDPOINTS with a
reason. If this test fails, the route either needs `@require_auth` or an entry
in the allowlist.
"""

from __future__ import annotations

import pytest

# Endpoint -> why it is intentionally unauthenticated.
PUBLIC_ENDPOINTS: dict[str, str] = {
    "api.health.health": "liveness probe, no data",
    "api.health.readiness": "readiness probe; exposes counts only (see docstring)",
    "api.health.mcp_readiness": "MCP probe for an external monitor; counts and ages only",
    "api.reports.report_problem": "public bug report; rate-limited, validated body",
    "api.webhooks.sns_webhook": "verified by AWS SNS X.509 signature, not a user session",
}


def _route_view_functions(app):
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        yield rule, app.view_functions[rule.endpoint]


def test_every_route_is_authenticated_or_allowlisted(app):
    unprotected = []
    for rule, view in _route_view_functions(app):
        marker = getattr(view, "__chisos_auth__", None)
        if marker == "required":
            continue
        if rule.endpoint in PUBLIC_ENDPOINTS:
            assert marker != "required", (
                f"{rule.endpoint} is allowlisted but now requires auth; "
                "remove it from PUBLIC_ENDPOINTS"
            )
            continue
        methods = ",".join(sorted(rule.methods - {"HEAD", "OPTIONS"}))
        unprotected.append(f"{methods:8} {rule.rule:45} -> {rule.endpoint}")

    assert not unprotected, (
        "Unauthenticated routes found. Add @require_auth, or add the endpoint to "
        "PUBLIC_ENDPOINTS with a reason:\n  " + "\n  ".join(sorted(unprotected))
    )


def test_public_allowlist_has_no_stale_entries(app):
    endpoints = {rule.endpoint for rule, _ in _route_view_functions(app)}
    stale = sorted(set(PUBLIC_ENDPOINTS) - endpoints)
    assert not stale, f"PUBLIC_ENDPOINTS references endpoints that no longer exist: {stale}"


@pytest.mark.parametrize("endpoint", sorted(PUBLIC_ENDPOINTS))
def test_allowlisted_endpoints_exist(app, endpoint):
    assert endpoint in app.view_functions, f"{endpoint} not registered"
