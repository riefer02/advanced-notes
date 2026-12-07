"""Prepare the isolated MCP pilot database from the verifier deployment."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import psycopg2
from psycopg2 import sql

from app.services.models import NoteMetadata
from app.services.storage import NoteStorage
from migrate import run_migrations


def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    database = urlsplit(database_url)
    if (
        os.getenv("RAILWAY_ENVIRONMENT_NAME") != "mcp-staging"
        or database.hostname != "mcp-db.railway.internal"
        or database.path != "/chisos_mcp_pilot"
    ):
        raise SystemExit("MCP pilot bootstrap requires the isolated staging database.")

    password = os.environ["MCP_PILOT_READ_ROLE_PASSWORD"]
    if len(password) < 24:
        raise SystemExit("MCP database role requires a generated password.")
    subject = os.getenv("MCP_PILOT_SUBJECT")
    if subject and not subject.startswith("user_"):
        raise SystemExit("MCP pilot subject must be a Clerk user ID.")

    if run_migrations() != 0:
        raise SystemExit("Could not migrate the MCP staging database.")
    connection = psycopg2.connect(database_url, connect_timeout=5)
    try:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(Path(__file__).with_name("provision_mcp_read_role.sql").read_text())
            if os.getenv("MCP_STAGING_PROVISION_WRITES") == "1":
                cursor.execute(Path(__file__).with_name("provision_mcp_write_role.sql").read_text())
            cursor.execute(
                sql.SQL("ALTER ROLE chisos_mcp PASSWORD {}").format(
                    sql.Literal(password)
                )
            )
    finally:
        connection.close()

    if subject:
        storage = NoteStorage(database_url=database_url)
        try:
            if not storage.list_notes(subject, folder="mcp-pilot", limit=1):
                storage.save_note(
                    subject,
                    "Synthetic note for the Chisos staging MCP read and revocation check.",
                    NoteMetadata(
                        title="Chisos MCP pilot note",
                        folder_path="mcp-pilot",
                        source="manual",
                    ),
                )
        finally:
            storage.engine.dispose()

    print("MCP staging database is ready.")


if __name__ == "__main__":
    main()
