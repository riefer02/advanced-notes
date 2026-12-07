import { defineRailway, image, preserve, project, service, volume } from "railway/iac";

export const partial = "chisos-mcp";

export default defineRailway((ctx) => {
  if (!ctx.isEnvironment("mcp-staging")) {
    throw new Error("This configuration targets the isolated mcp-staging environment.");
  }

  const data = volume("mcp-db-data", { region: "us-east4-eqdc4a", sizeMB: 1024 });
  const db = service("mcp-db", {
    source: image("pgvector/pgvector:pg18@sha256:38681dc6eaf55308e2a4c6de392d131652dcfac70e1263e35cd9b5ea3fe39782"),
    volumeMounts: { "/var/lib/postgresql": data },
    env: {
      POSTGRES_DB: "chisos_mcp_pilot",
      POSTGRES_USER: "postgres",
      POSTGRES_PASSWORD: preserve(),
    },
  });

  const verifier = service("mcp-verifier", {
    preDeploy: "python bootstrap_mcp_staging.py",
    start: "gunicorn -b '[::]:8080' -w 1 -k gthread --threads 4 'app.mcp_oauth:create_private_verifier_app()'",
    healthcheck: "/healthz",
    healthcheckTimeout: 30,
    env: {
      PORT: "8080",
      RAILPACK_PYTHON_VERSION: "3.11",
      DATABASE_URL: preserve(),
      CLERK_SECRET_KEY: preserve(),
      MCP_PILOT_READ_ROLE_PASSWORD: preserve(),
      MCP_INTERNAL_VERIFY_SECRET: preserve(),
      MCP_RESOURCE_URL: preserve(),
      MCP_OAUTH_CLIENT_IDS: preserve(),
      MCP_PRIVATE_VERIFIER_ENABLED: preserve(),
      MCP_PILOT_SUBJECT: preserve(),
      MCP_STAGING_PROVISION_WRITES: preserve(),
    },
  });

  const gateway = service("mcp-gateway", {
    start: "python -m app.mcp_gateway",
    healthcheck: "/healthz",
    healthcheckTimeout: 30,
    env: {
      MCP_BIND_HOST: "0.0.0.0",
      MCP_GATEWAY_ENABLED: preserve(),
      MCP_WRITES_ENABLED: preserve(),
      MCP_IDEMPOTENCY_KEY: preserve(),
      MCP_TOKEN_DIGEST_KEY: preserve(),
      MCP_ALLOWED_SUBJECTS: verifier.env.MCP_PILOT_SUBJECT,
      MCP_DATABASE_URL: preserve(),
      MCP_CURSOR_SIGNING_KEY: preserve(),
      MCP_CLERK_ISSUER: preserve(),
      MCP_RESOURCE_URL: preserve(),
      MCP_WEB_ORIGIN: preserve(),
      MCP_INTERNAL_VERIFY_SECRET: preserve(),
      MCP_INTERNAL_VERIFY_URL: preserve(),
      DB_POOL_SIZE: "4",
      DB_MAX_OVERFLOW: "0",
      RAILPACK_PYTHON_VERSION: "3.11",
    },
  });

  const worker = service("mcp-embedding-worker", {
    start: "python -m app.services.note_embedding_worker",
    env: {
      APP_ENV: "production",
      DATABASE_URL: verifier.env.DATABASE_URL,
      OPENAI_API_KEY: preserve(),
      DB_POOL_SIZE: "2",
      DB_MAX_OVERFLOW: "0",
      RAILPACK_PYTHON_VERSION: "3.11",
    },
  });

  const webApi = service("mcp-web-api", {
    start: "gunicorn -b 0.0.0.0:8080 -w 1 -k gthread --threads 4 wsgi:app",
    healthcheck: "/api/health",
    healthcheckTimeout: 30,
    env: {
      APP_ENV: "production",
      PORT: "8080",
      DATABASE_URL: verifier.env.DATABASE_URL,
      CLERK_DOMAIN: preserve(),
      CLERK_ALLOWED_SUBJECTS: verifier.env.MCP_PILOT_SUBJECT,
      FRONTEND_URL: "http://localhost:5173",
      OPENAI_API_KEY: worker.env.OPENAI_API_KEY,
      MCP_RESOURCE_URL: gateway.env.MCP_RESOURCE_URL,
      MCP_TOKEN_DIGEST_KEY: gateway.env.MCP_TOKEN_DIGEST_KEY,
      MCP_ALLOWED_SUBJECTS: verifier.env.MCP_PILOT_SUBJECT,
      MCP_TOKEN_ISSUANCE_ENABLED: preserve(),
      AUDIO_CLIPS_ENABLED: "0",
      DB_POOL_SIZE: "4",
      DB_MAX_OVERFLOW: "0",
      RAILPACK_PYTHON_VERSION: "3.11",
    },
  });

  return project(ctx.projectName, { resources: [gateway, verifier, worker, webApi, db, data] });
});
