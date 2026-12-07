-- Apply as the database owner after migrations and provision_mcp_read_role.sql.
BEGIN;

GRANT SELECT, INSERT ON public.notes TO chisos_mcp;
GRANT UPDATE (title, summary, content, folder_path, folder_id, tags, updated_at,
              word_count, confidence, transcription_duration, model_version,
              source, language, version, archived_at, deleted_at)
    ON public.notes TO chisos_mcp;
GRANT SELECT, INSERT ON public.folders, public.tags TO chisos_mcp;
GRANT SELECT, INSERT, DELETE ON public.note_tags TO chisos_mcp;
GRANT SELECT, INSERT ON public.note_revisions TO chisos_mcp;

GRANT SELECT, INSERT ON public.mcp_account_states TO chisos_mcp;
GRANT UPDATE (user_id) ON public.mcp_account_states TO chisos_mcp;
GRANT SELECT ON public.mcp_personal_tokens TO chisos_mcp;
GRANT UPDATE (last_used_at) ON public.mcp_personal_tokens TO chisos_mcp;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.mcp_write_operations, public.mcp_write_counters TO chisos_mcp;
GRANT SELECT, INSERT, UPDATE ON public.note_embedding_jobs TO chisos_mcp;
GRANT INSERT ON public.mcp_audit_events TO chisos_mcp;

COMMIT;
