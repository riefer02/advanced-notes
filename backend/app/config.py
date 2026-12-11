"""
Configuration management for the application.

Loads environment variables and provides centralized config access.
"""

import os
import warnings

from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


# Environments that must enforce the production guards (no SQLite fallback,
# ProxyFix, required config). Kept as one set so `create_app`, `database.py`,
# and readiness cannot drift apart.
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod", "staging"})

# PaaS markers that prove we are deployed even when APP_ENV/FLASK_ENV is
# missing. A deploy that forgets to set APP_ENV must not silently downgrade
# the guards above; detection fails closed instead.
PLATFORM_ENV_MARKERS = (
    "RAILWAY_ENVIRONMENT",
    "RAILWAY_PROJECT_ID",
    "RENDER",
    "DYNO",
    "FLY_APP_NAME",
    "K_SERVICE",
)


# OpenAI models this app has used that are already scheduled for shutdown.
# Kept as a warning (not an error) so a deploy that still pins an old model in
# an environment variable keeps working until the actual shutdown date.
DEPRECATED_OPENAI_MODELS: dict[str, str] = {
    "gpt-4o-mini": "2027-01-14",
    "gpt-4o-mini-2024-07-18": "2027-01-14",
    "gpt-4o": "2027-01-14",
    "gpt-4o-2024-08-06": "2027-01-14",
    "gpt-4o-2024-11-20": "2027-01-14",
    "gpt-4.1": "2027-01-14",
    "gpt-4.1-2025-04-14": "2027-01-14",
    "whisper-1": "2027-02-26",
    "gpt-4o-transcribe": "2027-02-26",
    "gpt-4o-mini-transcribe": "2027-02-26",
    "gpt-4o-mini-transcribe-2025-12-15": "2027-02-26",
    "gpt-4o-transcribe-diarize": "2027-02-26",
}


class Config:
    """Application configuration"""

    # Request body limits (bytes). Global cap applies to every request; the
    # per-endpoint caps below are enforced by routes before/while reading.
    MAX_CONTENT_LENGTH: int = int(os.getenv("MAX_CONTENT_LENGTH", str(26 * 1024 * 1024)))
    MAX_AUDIO_BYTES: int = 25 * 1024 * 1024  # OpenAI transcription limit
    MAX_IMAGE_BYTES: int = 6 * 1024 * 1024  # per vinyl image
    MAX_AVATAR_BYTES: int = 1 * 1024 * 1024  # per avatar image
    # Direct-to-S3 audio uploads bypass Flask's body cap, so bound the amount
    # of not-yet-finalised audio one account can leave in the bucket.
    MAX_PENDING_AUDIO_CLIPS: int = int(os.getenv("MAX_PENDING_AUDIO_CLIPS", "40"))
    MAX_PENDING_AUDIO_BYTES: int = int(
        os.getenv("MAX_PENDING_AUDIO_BYTES", str(512 * 1024 * 1024))
    )
    # Per-user in-flight AI request cap. Monthly quota is a read-then-act check,
    # so a burst of parallel requests can overrun it; this bounds the overrun.
    MAX_CONCURRENT_AI_CALLS: int = int(os.getenv("MAX_CONCURRENT_AI_CALLS", "2"))
    # Audio bytes included in one account export. The ZIP is streamed to disk,
    # so this bounds disk as well as time; note data is always included.
    MAX_EXPORT_AUDIO_BYTES: int = int(
        os.getenv("MAX_EXPORT_AUDIO_BYTES", str(2 * 1024 * 1024 * 1024))
    )
    # SQLite has no ANN index, so semantic search scores vectors in Python.
    # Bound the scan to the most recently updated embeddings on that dialect.
    SQLITE_SEMANTIC_SCAN_LIMIT: int = int(
        os.getenv("SQLITE_SEMANTIC_SCAN_LIMIT", "2000")
    )

    # External call timeouts / retries. Every client must be bounded so a
    # hung provider cannot pin sync gunicorn workers indefinitely.
    OPENAI_TIMEOUT_SECONDS: float = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "30"))
    OPENAI_TRANSCRIPTION_TIMEOUT_SECONDS: float = float(
        os.getenv("OPENAI_TRANSCRIPTION_TIMEOUT_SECONDS", "120")
    )
    # Total budget for the capture pipeline (S3 + ASR + optional enrichment).
    # Must stay below Gunicorn's --timeout (420s).
    TRANSCRIPTION_REQUEST_BUDGET_SECONDS: float = float(
        os.getenv("TRANSCRIPTION_REQUEST_BUDGET_SECONDS", "360")
    )
    # A retry must fit inside the request budget: 2 attempts at 30s is 60s
    # per call, and /ask makes up to three calls. Keep gunicorn's timeout
    # above the worst-case total (see Procfile).
    OPENAI_MAX_RETRIES: int = int(os.getenv("OPENAI_MAX_RETRIES", "1"))
    # Must match the pgvector column width used by the embedding tables.
    EMBEDDING_DIMENSIONS: int = int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))
    JWKS_TIMEOUT_SECONDS: float = float(os.getenv("JWKS_TIMEOUT_SECONDS", "5"))
    JWKS_ATTEMPTS: int = int(os.getenv("JWKS_ATTEMPTS", "2"))

    # Optional: used only for best-effort Clerk user deletion after a purge.
    CLERK_SECRET_KEY: str | None = os.getenv("CLERK_SECRET_KEY")

    # Public "report a problem" endpoint: per-IP and per-user limits.
    REPORT_RATE_LIMIT_PER_IP: int = int(os.getenv("REPORT_RATE_LIMIT_PER_IP", "3"))
    REPORT_RATE_LIMIT_PER_USER: int = int(os.getenv("REPORT_RATE_LIMIT_PER_USER", "2"))
    REPORT_RATE_WINDOW_SECONDS: int = int(os.getenv("REPORT_RATE_WINDOW_SECONDS", "600"))

    # Database pool / connect bounds.
    DB_CONNECT_TIMEOUT_SECONDS: int = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "5"))
    DB_POOL_SIZE: int = int(os.getenv("DB_POOL_SIZE", "5"))
    DB_MAX_OVERFLOW: int = int(os.getenv("DB_MAX_OVERFLOW", "10"))
    DB_POOL_TIMEOUT_SECONDS: int = int(os.getenv("DB_POOL_TIMEOUT_SECONDS", "10"))
    DB_POOL_RECYCLE_SECONDS: int = int(os.getenv("DB_POOL_RECYCLE_SECONDS", "1800"))
    DB_STATEMENT_TIMEOUT_MS: int = int(
        os.getenv("DB_STATEMENT_TIMEOUT_MS", "20000")
    )
    DB_IDLE_TRANSACTION_TIMEOUT_MS: int = int(
        os.getenv("DB_IDLE_TRANSACTION_TIMEOUT_MS", "60000")
    )
    SQLITE_LOCK_TIMEOUT_SECONDS: int = int(os.getenv("SQLITE_LOCK_TIMEOUT_SECONDS", "15"))

    # Flask settings
    FLASK_ENV: str = os.getenv("FLASK_ENV", "development")
    # Generic environment name (preferred for non-Flask deployments).
    # Use APP_ENV; fall back to FLASK_ENV. Do not use the generic `ENV` shell
    # variable: containers often set it to a profile path like /etc/profile.
    APP_ENV: str | None = os.getenv("APP_ENV") or os.getenv("FLASK_ENV")

    # OpenAI settings (used for both transcription and GPT categorization)
    OPENAI_API_KEY: str | None = os.getenv("OPENAI_API_KEY")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-6-luna")
    # Reasoning models (GPT-6/GPT-5/o-series) default to medium effort, which
    # adds latency and output tokens to short structured-output calls. "none"
    # keeps behavior close to the old gpt-4o-mini path and allows temperature.
    OPENAI_REASONING_EFFORT: str = os.getenv("OPENAI_REASONING_EFFORT", "none")
    # Models that document `reasoning_effort="none"`; others reject it.
    REASONING_NONE_MODEL_PREFIXES: tuple[str, ...] = (
        "gpt-6-luna",
        "gpt-6.1-terra",
        "gpt-6-sol",
    )
    OPENAI_EMBEDDING_MODEL: str = os.getenv(
        "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
    )

    # Vision extraction (meal photos, vinyl covers). MEAL_VISION_MODEL is the
    # historical name and still wins when set.
    OPENAI_VISION_MODEL: str = (
        os.getenv("MEAL_VISION_MODEL")
        or os.getenv("OPENAI_VISION_MODEL")
        or "gpt-4.1-mini"
    )

    # Transcription settings
    # gpt-transcribe replaces the gpt-4o-*-transcribe family, which shuts down
    # on 2027-02-26. It has no dated snapshot, so the alias is the only option.
    TRANSCRIBE_MODEL: str = os.getenv("TRANSCRIBE_MODEL", "gpt-transcribe")

    # Object storage (S3) settings for audio clips
    S3_BUCKET: str | None = os.getenv("S3_BUCKET")
    AWS_REGION: str | None = os.getenv("AWS_REGION")
    AWS_ACCESS_KEY_ID: str | None = os.getenv("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY: str | None = os.getenv("AWS_SECRET_ACCESS_KEY")
    # Optional override (useful for S3-compatible endpoints like MinIO/R2)
    S3_ENDPOINT_URL: str | None = os.getenv("S3_ENDPOINT_URL")
    # Optional prefix to isolate objects by environment within a single bucket.
    # If unset, we default to APP_ENV/ENV, then FLASK_ENV (e.g. 'development', 'production').
    S3_KEY_PREFIX: str | None = os.getenv("S3_KEY_PREFIX")
    # Signed URL expirations (seconds)
    S3_PRESIGN_PUT_EXPIRES_SECONDS: int = int(
        os.getenv("S3_PRESIGN_PUT_EXPIRES_SECONDS", "900")
    )
    S3_PRESIGN_GET_EXPIRES_SECONDS: int = int(
        os.getenv("S3_PRESIGN_GET_EXPIRES_SECONDS", "900")
    )

    # Email notifications via AWS SES
    SES_REGION: str | None = os.getenv("SES_REGION", "us-east-2")
    SES_SENDER_EMAIL: str | None = os.getenv("SES_SENDER_EMAIL")
    # Sending must use a configuration set for SES to publish events to SNS.
    SES_CONFIGURATION_SET: str | None = os.getenv("SES_CONFIGURATION_SET")
    # SNS topic that receives SES bounce/complaint notifications. Required
    # before the webhook will accept anything.
    SES_SNS_TOPIC_ARN: str | None = os.getenv("SES_SNS_TOPIC_ARN")
    SES_SNS_AUTO_CONFIRM: bool = (
        os.getenv("SES_SNS_AUTO_CONFIRM", "false").lower() in {"1", "true", "yes", "on"}
    )
    SES_SNS_MAX_MESSAGE_AGE_SECONDS: int = int(
        os.getenv("SES_SNS_MAX_MESSAGE_AGE_SECONDS", "3600")
    )
    ADMIN_EMAIL: str | None = os.getenv("ADMIN_EMAIL")
    # instant | digest | off — controls per-signup notifications. Digest
    # sends one daily summary instead of one email per new user.
    NEW_USER_NOTIFICATION_MODE: str = os.getenv("NEW_USER_NOTIFICATION_MODE", "instant")
    # SES credentials — fall back to existing AWS creds (shared with S3)
    SES_ACCESS_KEY_ID: str | None = os.getenv("SES_ACCESS_KEY_ID") or os.getenv("AWS_ACCESS_KEY_ID")
    SES_SECRET_ACCESS_KEY: str | None = os.getenv("SES_SECRET_ACCESS_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY")

    # Cost alerting
    MONTHLY_COST_ALERT_THRESHOLD_USD: float = float(
        os.getenv("MONTHLY_COST_ALERT_THRESHOLD_USD", "5.0")
    )

    # Operations / admin access. ADMIN_USER_IDS is a comma-separated list of
    # Clerk "sub" values; email addresses are NOT an authorization boundary.
    ADMIN_USER_IDS: str | None = os.getenv("ADMIN_USER_IDS")
    OPS_DIGEST_HOUR_UTC: int = int(os.getenv("OPS_DIGEST_HOUR_UTC", "9"))
    OPS_WORKER_STALE_SECONDS: int = int(os.getenv("OPS_WORKER_STALE_SECONDS", "120"))
    OPS_OUTBOX_STALE_SECONDS: int = int(os.getenv("OPS_OUTBOX_STALE_SECONDS", "900"))
    OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS: int = int(
        os.getenv("OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS", "180")
    )
    OPS_MCP_EMBEDDING_BACKLOG_SECONDS: int = int(
        os.getenv("OPS_MCP_EMBEDDING_BACKLOG_SECONDS", "300")
    )
    OPS_MCP_REVOCATION_BACKLOG_COUNT: int = int(
        os.getenv("OPS_MCP_REVOCATION_BACKLOG_COUNT", "50")
    )
    OPS_MCP_REVOCATION_BACKLOG_SECONDS: int = int(
        os.getenv("OPS_MCP_REVOCATION_BACKLOG_SECONDS", "900")
    )

    @classmethod
    def admin_emails(cls) -> list[str]:
        """Admin recipients: ADMIN_EMAILS (comma-separated) or ADMIN_EMAIL."""
        raw = os.getenv("ADMIN_EMAILS") or cls.ADMIN_EMAIL or ""
        return [address.strip() for address in raw.split(",") if address.strip()]

    @classmethod
    def admin_user_ids(cls) -> list[str]:
        """Clerk user IDs allowed to call /api/admin/*."""
        raw = os.getenv("ADMIN_USER_IDS") or cls.ADMIN_USER_IDS or ""
        return [value.strip() for value in raw.split(",") if value.strip()]

    @classmethod
    def environment_name(cls) -> str:
        """Deployment environment label (never a secret).

        An explicit APP_ENV/FLASK_ENV always wins. When neither is set we fail
        closed on known PaaS markers: a deploy that forgets the variable must
        not silently disable the production guards (ProxyFix, config
        validation, and the SQLite refusal in ``database.py``).

        Read from the environment rather than the import-time class attributes
        so tests and late-bound config (Railway injects vars at boot) agree. The
        class attributes remain a fallback for callers (and tests) that pin the
        value in-process; the implicit "development" default is ignored so it
        cannot mask a platform marker.
        """
        raw = (os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "").strip().lower()
        if not raw:
            for candidate in (cls.APP_ENV, cls.FLASK_ENV):
                value = (candidate or "").strip().lower()
                if value and value != "development":
                    raw = value
                    break
        if raw:
            return raw
        if any(os.getenv(key) for key in PLATFORM_ENV_MARKERS):
            return "production"
        return "development"

    @classmethod
    def is_production(cls) -> bool:
        """True for deployments that must enforce production guards."""
        return cls.environment_name() in PRODUCTION_ENVIRONMENTS

    @classmethod
    def release_sha(cls) -> str | None:
        """Best-effort commit identifier for ops events and readiness."""
        return (
            os.getenv("RAILWAY_GIT_COMMIT_SHA")
            or os.getenv("GIT_COMMIT_SHA")
            or os.getenv("RENDER_GIT_COMMIT")
        )

    @classmethod
    def require_worker_heartbeat(cls) -> bool:
        """Only production-like deployments should fail readiness for workers."""
        return cls.is_production()

    @classmethod
    def email_enabled(cls) -> bool:
        """
        Check if email notifications are properly configured.

        Returns True when SES credentials and at least one admin recipient
        are set.
        """
        return bool(
            cls.admin_emails()
            and cls.SES_ACCESS_KEY_ID
            and cls.SES_SECRET_ACCESS_KEY
        )

    @classmethod
    def audio_clips_enabled(cls) -> bool:
        """
        Feature flag for audio clip storage/upload/playback.

        Default: disabled (opt-in).
        """
        raw = (os.getenv("AUDIO_CLIPS_ENABLED", "false") or "").strip().lower()
        return raw in {"1", "true", "yes", "on"}

    @classmethod
    def validate_audio_clips(cls) -> None:
        """
        Validate configuration required when audio clips are enabled.

        We intentionally keep the requirements minimal to support multiple providers:
        - Bucket is always required.
        - Region/credentials may be optional for some S3-compatible setups or IAM roles.
        """
        if not cls.audio_clips_enabled():
            return
        if not (os.getenv("S3_BUCKET") or cls.S3_BUCKET):
            raise ValueError("AUDIO_CLIPS_ENABLED is true but S3_BUCKET is not set")

    @classmethod
    def effective_s3_key_prefix(cls) -> str:
        """
        Resolve the effective object key prefix for S3, normalized to a small set of values.

        Priority:
          1) S3_KEY_PREFIX (explicit override)
          2) APP_ENV (generic)
          3) Platform detection / FLASK_ENV (fallback)
        """

        raw = (cls.S3_KEY_PREFIX or cls.environment_name()).strip()
        if not raw:
            return ""

        # Normalize: lowercase, remove slashes, trim whitespace/underscores.
        v = raw.strip().lower().strip().strip("/").replace(" ", "-").replace("_", "-")
        v = v.strip("-")

        # Canonicalize common variants to stable prefixes.
        aliases = {
            "prod": "prod",
            "production": "prod",
            "live": "prod",
            "release": "prod",
            "dev": "dev",
            "development": "dev",
            "local": "dev",
            "staging": "staging",
            "stage": "staging",
            "test": "test",
            "testing": "test",
            "ci": "test",
        }
        return aliases.get(v, v)

    # ------------------------------------------------------------------
    # Environment accessors (rule 21: only this module reads the environment)
    # ------------------------------------------------------------------
    @classmethod
    def clerk_domain(cls) -> str:
        return os.getenv("CLERK_DOMAIN", "clerk.your-domain.com")

    @classmethod
    def clerk_allowed_subjects(cls) -> frozenset[str] | None:
        raw = os.getenv("CLERK_ALLOWED_SUBJECTS")
        return None if raw is None else frozenset(raw.split())

    @classmethod
    def clerk_secret_key(cls) -> str:
        return os.environ["CLERK_SECRET_KEY"]

    @classmethod
    def frontend_url(cls) -> str | None:
        return os.getenv("FRONTEND_URL")

    @classmethod
    def flask_env(cls) -> str:
        return os.getenv("FLASK_ENV", "")

    @classmethod
    def is_development(cls) -> bool:
        return cls.flask_env() == "development"

    @classmethod
    def sentry_dsn(cls) -> str | None:
        return os.getenv("SENTRY_DSN")

    @classmethod
    def database_url(cls) -> str | None:
        return os.getenv("DATABASE_URL")

    @classmethod
    def allow_sqlite(cls) -> bool:
        return os.getenv("ALLOW_SQLITE", "").strip().lower() in {"1", "true", "yes"}

    @classmethod
    def openai_configured(cls) -> bool:
        return bool(cls.OPENAI_API_KEY)

    # -- MCP -----------------------------------------------------------
    @classmethod
    def _flag(cls, name: str) -> bool:
        return os.getenv(name) == "1"

    @classmethod
    def mcp_private_verifier_enabled(cls) -> bool:
        return cls._flag("MCP_PRIVATE_VERIFIER_ENABLED")

    @classmethod
    def mcp_token_issuance_enabled(cls) -> bool:
        return cls._flag("MCP_TOKEN_ISSUANCE_ENABLED")

    @classmethod
    def mcp_gateway_enabled(cls) -> bool:
        return cls._flag("MCP_GATEWAY_ENABLED")

    @classmethod
    def mcp_writes_enabled(cls) -> bool:
        return cls._flag("MCP_WRITES_ENABLED")

    @classmethod
    def mcp_requests_per_second(cls) -> float:
        return float(os.getenv("MCP_REQUESTS_PER_SECOND", "8"))

    @classmethod
    def mcp_requests_per_burst(cls) -> int:
        return int(os.getenv("MCP_REQUESTS_PER_BURST", "16"))

    @classmethod
    def mcp_global_requests_per_second(cls) -> float:
        return float(os.getenv("MCP_GLOBAL_REQUESTS_PER_SECOND", "20"))

    @classmethod
    def mcp_global_requests_per_burst(cls) -> int:
        return int(os.getenv("MCP_GLOBAL_REQUESTS_PER_BURST", "40"))

    @classmethod
    def mcp_resource_url(cls) -> str:
        return os.environ["MCP_RESOURCE_URL"]

    @classmethod
    def mcp_configured(cls) -> bool:
        """True when this deployment serves or issues MCP credentials."""
        return bool(os.getenv("MCP_RESOURCE_URL"))

    @classmethod
    def mcp_clerk_issuer(cls) -> str:
        return os.environ["MCP_CLERK_ISSUER"]

    @classmethod
    def mcp_web_origin(cls) -> str:
        return os.environ["MCP_WEB_ORIGIN"]

    @classmethod
    def mcp_allowed_origins(cls) -> tuple[str, ...]:
        return tuple(os.getenv("MCP_ALLOWED_ORIGINS", "").split())

    @classmethod
    def mcp_database_url(cls) -> str:
        return os.environ["MCP_DATABASE_URL"]

    @classmethod
    def mcp_cursor_signing_key(cls) -> str:
        return os.environ["MCP_CURSOR_SIGNING_KEY"]

    @classmethod
    def mcp_internal_verify_url(cls) -> str:
        return os.environ["MCP_INTERNAL_VERIFY_URL"]

    @classmethod
    def mcp_internal_verify_secret(cls) -> str:
        return os.environ["MCP_INTERNAL_VERIFY_SECRET"]

    @classmethod
    def mcp_oauth_client_ids(cls) -> frozenset[str]:
        return frozenset(os.getenv("MCP_OAUTH_CLIENT_IDS", "").split())

    @classmethod
    def mcp_bind_host(cls) -> str:
        return os.getenv("MCP_BIND_HOST", "127.0.0.1")

    @classmethod
    def mcp_port(cls) -> int:
        return int(os.getenv("PORT", "8000"))

    @classmethod
    def forwarded_allow_ips(cls) -> str:
        return os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1")

    @classmethod
    def mcp_allowed_subjects(cls) -> frozenset[str]:
        """Require an explicit account list for the hosted MCP pilot."""
        return frozenset(os.getenv("MCP_ALLOWED_SUBJECTS", "").split())

    @classmethod
    def mcp_secret(cls, name: str) -> str | None:
        value = os.getenv(name)
        if value is not None and len(value.encode()) < 32:
            raise ValueError(f"{name} must contain at least 32 bytes.")
        return value

    @classmethod
    def warn_deprecated_models(cls) -> None:
        """Warn (but don't fail) when an env var points at a retired model."""
        for model in (cls.OPENAI_MODEL, cls.TRANSCRIBE_MODEL):
            shutdown = DEPRECATED_OPENAI_MODELS.get(model)
            if shutdown:
                warnings.warn(
                    f"OpenAI model {model!r} is deprecated and shuts down on "
                    f"{shutdown}. Update OPENAI_MODEL/TRANSCRIBE_MODEL before then.",
                    stacklevel=2,
                )

    @classmethod
    def validate(cls):
        """Validate required configuration with one explicit error list."""
        errors = []

        if not cls.OPENAI_API_KEY:
            errors.append("OPENAI_API_KEY is not set")
        if cls.is_production():
            if not os.getenv("CLERK_DOMAIN"):
                errors.append("CLERK_DOMAIN is not set")
            if not os.getenv("FRONTEND_URL"):
                errors.append("FRONTEND_URL is not set")
            if not os.getenv("DATABASE_URL") and os.getenv(
                "ALLOW_SQLITE", ""
            ).lower() not in {"1", "true", "yes"}:
                errors.append("DATABASE_URL is not set")

        cls.warn_deprecated_models()

        if errors:
            raise ValueError(f"Configuration errors: {', '.join(errors)}")


# Create config instance
config = Config()
