"""Application factory and its wiring steps.

`create_app` reads as a list of concerns; each concern lives in a small
function below so the factory itself stays under the complexity budget
(rule 7) and a wiring change has an obvious home.
"""

import re
from contextlib import suppress
from uuid import uuid4

from flask import Flask, g, jsonify, request
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .observability import configure_logging, init_sentry
from .services.container import Services, create_services

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def create_app(*, services: Services | None = None, testing: bool = False):
    app = Flask(__name__)

    # Global request-body cap. Individual endpoints enforce tighter limits.
    app.config["MAX_CONTENT_LENGTH"] = Config.MAX_CONTENT_LENGTH

    is_prod = Config.is_production()
    if not testing and is_prod:
        # Railway terminates TLS and appends the client address. Only the
        # right-most proxy hop is trusted; do not trust client-supplied XFF.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        app.config["TRUST_PROXY_HEADERS"] = True

    _configure_runtime(app, testing=testing, services=services)
    _configure_cors(app, is_prod=is_prod)
    _attach_services(app, services)
    _register_request_id(app)
    _register_error_handlers(app)
    return app


def _configure_runtime(
    app: Flask, *, testing: bool, services: Services | None
) -> None:
    """Test flag, logging/Sentry, and fail-fast config validation."""
    if testing:
        app.config["TESTING"] = True
        return

    configure_logging()
    init_sentry()
    # Fail fast with one explicit message for real deployments. Tests that
    # inject a full Services container are allowed to bypass client config.
    if services is None:
        Config.validate()
    # Require S3 only when audio clips are enabled.
    Config.validate_audio_clips()


def _configure_cors(app: Flask, *, is_prod: bool) -> None:
    """Browser origins: local Vite ports plus the deployed frontend URL."""
    allowed_origins: list[str] = []
    if not is_prod:
        allowed_origins.extend(
            [
                "http://localhost:5173",  # Local Vite dev server
                "http://localhost:5175",  # Alternate local port
            ]
        )
    frontend_url = Config.frontend_url()
    if frontend_url:
        allowed_origins.append(frontend_url)

    # In development, allow all origins for easier testing.
    if Config.is_development():
        CORS(
            app,
            resources={r"/*": {"origins": "*"}},
            supports_credentials=True,
            expose_headers=["Content-Disposition"],
        )
        return

    CORS(
        app,
        origins=allowed_origins,
        supports_credentials=True,
        expose_headers=["Content-Disposition"],
    )


def _attach_services(app: Flask, services: Services | None) -> None:
    """Dependency container, background worker, API blueprint, MCP verifier.

    In tests, callers pass `services=` to avoid initializing OpenAI-backed
    clients during app creation.
    """
    if services is not None:
        app.extensions["services"] = services
    elif not app.config.get("TESTING"):
        app.extensions["services"] = create_services()

    # Deliver queued admin notifications off the request path. Only the real
    # container gets a worker; tests pass custom services and must not spawn it.
    if not app.config.get("TESTING") and services is None:
        from .services.email_worker import start_email_worker

        start_email_worker(app)

    from .routes import api as api_bp

    app.register_blueprint(api_bp, url_prefix="/api")

    if Config.mcp_private_verifier_enabled():
        from .mcp_oauth import configure_private_verifier

        configure_private_verifier(app)


def _register_request_id(app: Flask) -> None:
    """Accept a bounded inbound request id, or generate one; echo it back."""

    @app.before_request
    def attach_request_id():
        candidate = (request.headers.get("X-Request-ID") or "").strip()
        g.request_id = candidate if _REQUEST_ID_RE.match(candidate) else str(uuid4())

    @app.after_request
    def echo_request_id(response):
        request_id = getattr(g, "request_id", None)
        if request_id:
            response.headers["X-Request-ID"] = request_id
        return response


def _register_error_handlers(app: Flask) -> None:
    """JSON errors only: Flask's HTML defaults break API clients."""
    from .errors import RequestValidationError

    @app.errorhandler(500)
    def handle_500(error):
        from .routes._helpers import report_server_error

        with suppress(Exception):
            report_server_error(getattr(error, "original_exception", None) or error)
        return {"error": "Internal server error"}, 500

    @app.errorhandler(RequestValidationError)
    def handle_request_validation(error: RequestValidationError):
        payload = {"error": error.message}
        if error.details:
            payload["details"] = error.details
        return jsonify(payload), 400

    @app.errorhandler(400)
    def handle_400(error):
        # Safety net for body parsing outside the route helpers.
        return jsonify({"error": "Bad request"}), 400

    @app.errorhandler(404)
    def handle_404(error):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def handle_405(error):
        return jsonify({"error": "Method not allowed"}), 405

    @app.errorhandler(413)
    def handle_413(error):
        return jsonify({"error": "Request body too large"}), 413

    @app.errorhandler(415)
    def handle_415(error):
        return jsonify({"error": "Unsupported media type; send application/json"}), 415
