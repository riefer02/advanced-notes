-- Run as the owner of the migrated Chisos database.
-- Set a login password separately through your secret manager or psql's \password.
BEGIN;

DO $role$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'chisos_mcp') THEN
        CREATE ROLE chisos_mcp LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 10;
    END IF;

    IF EXISTS (
        SELECT FROM pg_roles WHERE rolname = 'chisos_mcp'
        AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    ) OR EXISTS (
        SELECT FROM pg_auth_members WHERE member = 'chisos_mcp'::regrole
    ) THEN
        RAISE EXCEPTION 'chisos_mcp must be a dedicated unprivileged role';
    END IF;
END;
$role$;

DO $connect$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO chisos_mcp', current_database());
END;
$connect$;

GRANT USAGE ON SCHEMA public TO chisos_mcp;
GRANT SELECT ON public.alembic_version TO chisos_mcp;
GRANT SELECT (id, user_id, title, summary, folder_path, tags, content,
              created_at, updated_at, archived_at, deleted_at, version)
    ON public.notes TO chisos_mcp;

COMMIT;
