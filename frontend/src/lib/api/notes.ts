/**
 * Notes, search, ask, digests, and ask history API.
 */
import { apiRequest, apiUpload, audioFormData } from './core'

// ============================================================================
// Types
// ============================================================================

export interface TranscriptionMeta {
  device: string
  model: string
  language?: string | null
  sample_rate?: number
  duration?: number
  duration_sec?: number
}

export interface CategoryResult {
  note_id: string
  action: string
  title?: string
  summary?: string
  folder_path: string
  filename: string
  tags: string[]
  confidence: number
  reasoning: string
}

export interface ExtractedTodo {
  id: string
  user_id: string
  note_id: string | null
  title: string
  description: string | null
  status: 'suggested' | 'accepted' | 'completed'
  confidence: number | null
  extraction_context: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface TranscriptionResponse {
  text: string
  meta: TranscriptionMeta
  categorization: CategoryResult
  todos: ExtractedTodo[]
}

export type NoteView = 'active' | 'archived' | 'trash'

export interface Note {
  id: string
  title: string
  summary?: string | null
  content: string
  folder_path: string
  folder_id?: string | null
  tags: string[]
  confidence: number | null
  transcription_duration: number | null
  model_version: string | null
  word_count: number
  created_at: string
  updated_at: string
  source: string
  language?: string | null
  version: number
  pinned_at?: string | null
  archived_at?: string | null
  deleted_at?: string | null
}

export interface NoteRevision {
  id: string
  note_id: string
  version: number
  title: string
  summary: string | null
  content: string
  folder_path: string
  tags: string[]
  word_count: number
  edit_source: string
  created_at: string
}

export interface NoteRevisionsResponse {
  revisions: NoteRevision[]
  current_version: number
}

export interface FolderNode {
  name: string
  path: string
  note_count: number
  subfolders: FolderNode[]
}

export interface FolderTree {
  folders: FolderNode
}

export interface SearchResult {
  note: Note
  rank: number
  snippet: string
}

export interface NotesResponse {
  notes: Note[]
  total: number
  limit: number
  offset: number
  view?: NoteView
}

export interface SearchResponse {
  query: string
  results: SearchResult[]
}

export interface TagsResponse {
  tags: string[]
}

export interface AskTimeRange {
  start_date: string | null
  end_date: string | null
  timezone: string | null
  is_confident: boolean
}

export interface AskQueryPlan {
  intent: 'fact_lookup' | 'summary' | 'trend' | 'list' | 'timeline'
  time_range: AskTimeRange | null
  include_tags: string[]
  exclude_tags: string[]
  folder_paths: string[] | null
  keywords: string[]
  semantic_query: string
  result_limit: number
}

export interface AskSource {
  kind: 'note' | 'meal' | 'vinyl'
  source_id: string
  /** Present for note sources; kept for legacy clients. */
  note_id?: string | null
  title: string
  updated_at: string
  /** Present for meal sources (YYYY-MM-DD). */
  date?: string | null
  tags: string[]
  snippet: string
  score: number
}

export interface AskResponse {
  answer_markdown: string
  query_plan: AskQueryPlan
  sources: AskSource[]
  warnings: string[]
  followups: string[]
  ask_id: string
  debug?: Record<string, unknown>
}

export interface DigestResult {
  summary: string
  key_themes: string[]
  action_items: string[]
  digest_id: string
}

export type ReviewPeriod = 'week' | 'month'

export interface ReviewSource {
  source_id: string
  kind: 'note' | 'meal' | 'vinyl' | string
  title: string
  updated_at: string
  date?: string | null
  tags?: string[]
  snippet?: string
  score?: number
}

export interface ReviewResult {
  headline: string
  summary: string
  themes: string[]
  changes: string[]
  open_loops: string[]
  suggestions: string[]
  cited_source_ids: string[]
  digest_id: string | null
  period: ReviewPeriod
  start: string
  end: string
  sources: ReviewSource[]
}

export interface DigestHistoryItem {
  id: string
  user_id: string
  content: string
  created_at: string
}

export interface DigestsResponse {
  digests: DigestHistoryItem[]
  total: number
  limit: number
  offset: number
}

export interface AskHistoryItem {
  id: string
  user_id: string
  query: string
  query_plan_json: string
  answer_markdown: string
  cited_note_ids_json: string
  source_scores_json: string | null
  created_at: string
  /** Resolved by the backend for the history drawer. */
  cited_notes?: { id: string; title: string | null }[]
}

export interface AskHistoryResponse {
  items: AskHistoryItem[]
  total: number
  limit: number
  offset: number
}

// ============================================================================
// API Functions
// ============================================================================

export async function transcribeAudio(audioBlob: Blob): Promise<TranscriptionResponse> {
  return apiUpload<TranscriptionResponse>('/api/transcribe', audioFormData(audioBlob, 'recording'))
}

export async function fetchFolders(): Promise<FolderNode> {
  const data = await apiRequest<FolderTree>('GET', '/api/folders')
  return data.folders
}

export async function fetchNotes(
  folder?: string,
  limit = 50,
  offset = 0,
  view: NoteView = 'active'
): Promise<NotesResponse> {
  return apiRequest<NotesResponse>('GET', '/api/notes', {
    params: { folder, limit, offset, view },
  })
}

export async function fetchNote(noteId: string): Promise<Note> {
  return apiRequest<Note>('GET', `/api/notes/${noteId}`)
}

export interface NoteAudioResponse {
  clip: {
    id: string
    note_id: string | null
    mime_type: string
    bytes: number
    status: string
    storage_key: string
    duration_ms?: number | null
  }
  playback: {
    url: string
    expires_at: string
  }
}

export interface UpdateNoteInput {
  title?: string
  summary?: string | null
  content?: string
  folder_path?: string
  tags?: string[]
  /**
   * Version the edit was based on. The API returns 409 when the note moved on
   * (another tab/device) instead of silently overwriting or failing with 500.
   */
  version?: number
}

export interface CreateNoteInput {
  title?: string
  summary?: string | null
  content: string
  folder_path?: string
  tags?: string[]
}

export async function createNote(input: CreateNoteInput): Promise<Note> {
  return apiRequest<Note>('POST', '/api/notes', { body: input })
}

export async function fetchNoteAudio(noteId: string): Promise<NoteAudioResponse> {
  return apiRequest<NoteAudioResponse>('GET', `/api/notes/${noteId}/audio`)
}

export async function updateNote(noteId: string, input: UpdateNoteInput): Promise<Note> {
  return apiRequest<Note>('PUT', `/api/notes/${noteId}`, { body: input })
}

export async function deleteNote(noteId: string): Promise<void> {
  await apiRequest<{ success: boolean }>('DELETE', `/api/notes/${noteId}`)
}

export async function restoreNote(noteId: string): Promise<Note> {
  return apiRequest<Note>('POST', `/api/notes/${noteId}/restore`)
}

export async function purgeNote(noteId: string): Promise<void> {
  await apiRequest<{ success: boolean }>('DELETE', `/api/notes/${noteId}/permanent`)
}

export async function pinNote(noteId: string, pinned: boolean): Promise<Note> {
  return apiRequest<Note>('POST', `/api/notes/${noteId}/pin`, { body: { pinned } })
}

export async function archiveNote(noteId: string, archived: boolean): Promise<Note> {
  return apiRequest<Note>('POST', `/api/notes/${noteId}/archive`, {
    body: { archived },
  })
}

export async function fetchNoteRevisions(noteId: string): Promise<NoteRevisionsResponse> {
  return apiRequest<NoteRevisionsResponse>('GET', `/api/notes/${noteId}/revisions`)
}

export async function restoreNoteRevision(noteId: string, version: number): Promise<Note> {
  return apiRequest<Note>('POST', `/api/notes/${noteId}/revisions/${version}/restore`)
}

export async function searchNotes(query: string): Promise<SearchResult[]> {
  if (!query.trim()) {
    return []
  }
  const data = await apiRequest<SearchResponse>('GET', '/api/search', { params: { q: query } })
  return data.results
}

export async function fetchTags(): Promise<string[]> {
  const data = await apiRequest<TagsResponse>('GET', '/api/tags')
  return data.tags
}

export interface TagNotesResponse {
  tag: string
  notes: Note[]
  total: number
  limit: number
  offset: number
}

export async function fetchNotesByTagPage(
  tag: string,
  limit = 50,
  offset = 0
): Promise<TagNotesResponse> {
  return apiRequest<TagNotesResponse>('GET', `/api/tags/${encodeURIComponent(tag)}/notes`, {
    params: { limit, offset },
  })
}

export async function fetchNotesByTag(tag: string, limit = 50): Promise<Note[]> {
  const data = await fetchNotesByTagPage(tag, limit)
  return data.notes
}

export async function generateSummary(): Promise<DigestResult> {
  return apiRequest<DigestResult>('POST', '/api/summarize')
}

export async function generateReview(
  period: ReviewPeriod,
  endDate?: string
): Promise<ReviewResult> {
  return apiRequest<ReviewResult>('POST', '/api/reviews', {
    body: { period, ...(endDate ? { end_date: endDate } : {}) },
    timeoutMs: 180_000,
  })
}

export async function askNotes(
  query: string,
  maxResults = 12,
  debug = false
): Promise<AskResponse> {
  return apiRequest<AskResponse>('POST', '/api/ask', {
    body: { query, max_results: maxResults, debug },
  })
}

export async function fetchDigests(limit = 50, offset = 0): Promise<DigestsResponse> {
  return apiRequest<DigestsResponse>('GET', '/api/digests', { params: { limit, offset } })
}

export async function deleteDigest(digestId: string): Promise<void> {
  await apiRequest<{ success: boolean }>('DELETE', `/api/digests/${digestId}`)
}

export async function fetchAskHistory(limit = 50, offset = 0): Promise<AskHistoryResponse> {
  return apiRequest<AskHistoryResponse>('GET', '/api/ask-history', { params: { limit, offset } })
}

export async function deleteAskHistoryItem(askId: string): Promise<void> {
  await apiRequest<{ success: boolean }>('DELETE', `/api/ask-history/${askId}`)
}
