import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useMemo, useRef, useState } from 'react'
import { useQueries } from '@tanstack/react-query'

import { SlideOver } from '../components/ui/SlideOver'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { ChevronRight, MessageSquare, Trash2 } from 'lucide-react'
import { Callout, DetailCard, DetailCardHeader, DetailSection } from '@/components/ui/detail'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { PageHeader } from '@/components/ui/page-header'
import { NoteDetail } from '../components/NoteDetail'
import { AnswerMarkdown } from '../components/AnswerMarkdown'
import { useAppShell } from '../components/layout/AppShell'
import { fetchAskHistory, fetchDigests, fetchNote } from '../lib/api'
import type { AskHistoryItem, DigestHistoryItem, Note, ReviewResult } from '../lib/api'
import { queryKeys } from '../lib/queryKeys'
import { formatDateTime } from '../lib/format'
import { extractCitationIds, type CitationSource } from '../lib/citations'
import { track } from '../lib/analytics'
import { useDeleteAskHistoryItem, useDeleteDigest, useGenerateReview } from '../hooks/useNotes'

export const Route = createFileRoute('/review')({
  component: ReviewPage,
})

type TabKey = 'reviews' | 'ask'

const DIGEST_PAGE_SIZE = 50
const MAX_DIGEST_PAGES = 10
const ASK_PAGE_SIZE = 50
const MAX_ASK_PAGES = 10

interface ReviewSource {
  source_id: string
  kind: string
  title: string
  date?: string | null
  updated_at?: string
}

interface DigestContent {
  kind?: 'review'
  period?: 'week' | 'month'
  start?: string
  end?: string
  summary?: string
  key_themes?: string[]
  action_items?: string[]
  review?: {
    headline?: string
    summary?: string
    themes?: string[]
    changes?: string[]
    open_loops?: string[]
    suggestions?: string[]
  }
  sources?: ReviewSource[]
}

interface NormalizedReview {
  headline: string
  summary: string
  themes: string[]
  changes: string[]
  openLoops: string[]
  suggestions: string[]
  sources: ReviewSource[]
  period?: 'week' | 'month'
  start?: string
  end?: string
}

function normalizeDigest(parsed: DigestContent | null): NormalizedReview | null {
  if (!parsed) return null
  if (parsed.review) {
    return {
      headline: parsed.review.headline ?? firstSentence(parsed.review.summary ?? '') ?? 'Review',
      summary: parsed.review.summary ?? '',
      themes: parsed.review.themes ?? [],
      changes: parsed.review.changes ?? [],
      openLoops: parsed.review.open_loops ?? [],
      suggestions: parsed.review.suggestions ?? [],
      sources: parsed.sources ?? [],
      period: parsed.period,
      start: parsed.start,
      end: parsed.end,
    }
  }
  return {
    headline: parsed.summary ? firstSentence(parsed.summary) : 'Summary',
    summary: parsed.summary ?? '',
    themes: parsed.key_themes ?? [],
    changes: [],
    openLoops: [],
    suggestions: parsed.action_items ?? [],
    sources: parsed.sources ?? [],
  }
}

function parseDigestContent(content: string): DigestContent | null {
  try {
    const parsed = JSON.parse(content)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as DigestContent
    }
  } catch {
    // Legacy rows are plain text; the caller renders them directly.
  }
  return null
}

/** Collapse markdown into one readable line for list previews. */
function flattenMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function firstSentence(text: string): string {
  const flat = flattenMarkdown(text)
  if (!flat) return ''
  const match = flat.match(/^(.+?[.!?])(\s|$)/)
  const sentence = match ? match[1] : flat
  return sentence.length > 140 ? `${sentence.slice(0, 137).trimEnd()}…` : sentence
}

/** Malformed/partial JSON should not reach the drawer as punctuation soup. */
function digestFallbackText(content: string): string {
  const trimmed = content.trim()
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    return trimmed
      .replace(/[{}[\]"]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
  }
  return content
}

function digestTitle(digest: DigestHistoryItem): string {
  const parsed = normalizeDigest(parseDigestContent(digest.content))
  if (parsed?.headline) return parsed.headline
  return firstSentence(digestFallbackText(digest.content)) || 'Review'
}

function ReviewPage() {
  const [tab, setTab] = useState<TabKey>('reviews')
  const [period, setPeriod] = useState<'week' | 'month'>('week')
  const { openAsk } = useAppShell()
  const navigate = useNavigate()

  const [digestPages, setDigestPages] = useState(1)
  const digestQueries = useQueries({
    queries: Array.from({ length: digestPages }, (_, page) => ({
      queryKey: queryKeys.digests(DIGEST_PAGE_SIZE, page * DIGEST_PAGE_SIZE),
      queryFn: () => fetchDigests(DIGEST_PAGE_SIZE, page * DIGEST_PAGE_SIZE),
      staleTime: 30000,
    })),
  })
  const digests = digestQueries.flatMap((query) => query.data?.digests ?? [])
  const digestsLoading = digestQueries[0]?.isLoading ?? false
  const digestsError = digestQueries.find((query) => query.error)?.error ?? null

  const lastDigestQuery = digestQueries[digestQueries.length - 1]
  const lastDigestPageSize = lastDigestQuery?.data?.digests.length ?? 0
  const digestsTotal = digestQueries[0]?.data?.total ?? 0
  const hasMoreDigests =
    digestPages < MAX_DIGEST_PAGES &&
    (lastDigestPageSize >= DIGEST_PAGE_SIZE || digestsTotal > digests.length)
  const isLoadingMoreDigests = digestPages > 1 && (lastDigestQuery?.isLoading ?? false)

  const [askPages, setAskPages] = useState(1)
  const askQueries = useQueries({
    queries: Array.from({ length: askPages }, (_, page) => ({
      queryKey: queryKeys.askHistory(ASK_PAGE_SIZE, page * ASK_PAGE_SIZE),
      queryFn: () => fetchAskHistory(ASK_PAGE_SIZE, page * ASK_PAGE_SIZE),
      staleTime: 30000,
    })),
  })
  const askItems = askQueries.flatMap((query) => query.data?.items ?? [])
  const askLoading = askQueries[0]?.isLoading ?? false
  const askError = askQueries.find((query) => query.error)?.error ?? null
  const lastAskQuery = askQueries[askQueries.length - 1]
  const lastAskPageSize = lastAskQuery?.data?.items.length ?? 0
  const askTotal = askQueries[0]?.data?.total ?? 0
  const hasMoreAsk =
    askPages < MAX_ASK_PAGES && (lastAskPageSize >= ASK_PAGE_SIZE || askTotal > askItems.length)
  const isLoadingMoreAsk = askPages > 1 && (lastAskQuery?.isLoading ?? false)

  const deleteDigestMutation = useDeleteDigest()
  const deleteAskMutation = useDeleteAskHistoryItem()
  const generateReviewMutation = useGenerateReview()

  const [selectedDigest, setSelectedDigest] = useState<DigestHistoryItem | null>(null)
  const [selectedAsk, setSelectedAsk] = useState<AskHistoryItem | null>(null)

  const [selectedSourceNote, setSelectedSourceNote] = useState<Note | null>(null)
  const [isLoadingSourceNote, setIsLoadingSourceNote] = useState(false)
  const [sourceNoteError, setSourceNoteError] = useState<string | null>(null)
  const [sourceNoteDirty, setSourceNoteDirty] = useState(false)
  const [confirmDiscardSource, setConfirmDiscardSource] = useState(false)
  const sourceRequestRef = useRef(0)

  const [inlineResult, setInlineResult] = useState<ReviewResult | null>(null)
  const [summaryError, setSummaryError] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'digest' | 'ask'
    id: string
  } | null>(null)

  const parsedDigest = useMemo(() => {
    if (!selectedDigest) return null
    return parseDigestContent(selectedDigest.content)
  }, [selectedDigest])

  const normalizedDigest = useMemo(() => normalizeDigest(parsedDigest), [parsedDigest])

  const reviewSources = useMemo<CitationSource[]>(
    () =>
      (normalizedDigest?.sources ?? []).map((source) => ({
        sourceId: source.source_id,
        title: source.title,
        kind: source.kind,
      })),
    [normalizedDigest]
  )

  const inlineSources = useMemo<CitationSource[]>(
    () =>
      (inlineResult?.sources ?? []).map((source) => ({
        sourceId: source.source_id,
        title: source.title,
        kind: source.kind,
      })),
    [inlineResult]
  )

  const parsedAsk = useMemo(() => {
    if (!selectedAsk) return null
    let cited: string[] = []
    try {
      cited = JSON.parse(selectedAsk.cited_note_ids_json)
    } catch (error) {
      console.warn('Unable to parse cited note IDs JSON', error)
    }
    return { cited }
  }, [selectedAsk])

  const citedNoteTitles = useMemo(() => {
    const citations = selectedAsk?.cited_notes ?? []
    return new Map(citations.map((note) => [note.id, note.title]))
  }, [selectedAsk])

  // Inline `[n]` chips in the stored answer match this order. Older rows have
  // no resolved citation list, so fall back to the markers in the answer text.
  const askCitationSources = useMemo(() => {
    const cited = parsedAsk?.cited ?? []
    const ids = cited.length > 0 ? cited : extractCitationIds(selectedAsk?.answer_markdown ?? '')
    return ids.map((id) => {
      const noteId = id.replace(/^note:/i, '')
      return {
        sourceId: `note:${noteId}`,
        title: citedNoteTitles.get(noteId) ?? `Note ${noteId.slice(0, 8)}`,
        kind: 'note' as const,
      }
    })
  }, [parsedAsk, citedNoteTitles, selectedAsk])

  const closeSourceNote = () => {
    // Invalidate any in-flight fetch so a late response cannot reopen the drawer.
    sourceRequestRef.current += 1
    setIsLoadingSourceNote(false)
    setSourceNoteError(null)
    setSelectedSourceNote(null)
    setSourceNoteDirty(false)
  }

  const requestCloseSourceNote = () => {
    if (sourceNoteDirty) {
      setConfirmDiscardSource(true)
      return
    }
    closeSourceNote()
  }

  const openSourceNote = async (noteId: string) => {
    const requestId = sourceRequestRef.current + 1
    sourceRequestRef.current = requestId
    setIsLoadingSourceNote(true)
    setSourceNoteError(null)
    setSourceNoteDirty(false)
    try {
      const note = await fetchNote(noteId)
      if (sourceRequestRef.current === requestId) setSelectedSourceNote(note)
    } catch {
      if (sourceRequestRef.current === requestId) setSourceNoteError('Failed to load note')
    } finally {
      if (sourceRequestRef.current === requestId) setIsLoadingSourceNote(false)
    }
  }

  const openHistoryCitation = (sourceId: string) => {
    void openSourceNote(sourceId.replace(/^note:/i, ''))
  }

  const findReviewSource = (sourceId: string) =>
    normalizedDigest?.sources.find((source) => source.source_id === sourceId) ??
    inlineResult?.sources.find((source) => source.source_id === sourceId)

  const openReviewSource = (sourceId: string) => {
    if (sourceId.startsWith('note:')) {
      void openSourceNote(sourceId.slice('note:'.length))
      return
    }
    if (sourceId.startsWith('meal:')) {
      const source = findReviewSource(sourceId)
      navigate({ to: '/meals', search: source?.date ? { date: source.date } : {} })
      return
    }
    if (sourceId.startsWith('vinyl:')) {
      navigate({ to: '/vinyl', search: { record: sourceId.slice('vinyl:'.length) } })
    }
  }

  const handleConfirmDelete = async () => {
    if (!pendingDelete) return
    const target = pendingDelete
    setDeleteError(null)
    try {
      if (target.kind === 'digest') {
        await deleteDigestMutation.mutateAsync(target.id)
        setSelectedDigest(null)
      } else {
        await deleteAskMutation.mutateAsync(target.id)
        setSelectedAsk(null)
      }
    } catch {
      setDeleteError(
        target.kind === 'digest' ? 'Failed to delete digest' : 'Failed to delete Ask history item'
      )
    }
  }

  const handleGenerateReview = () => {
    setSummaryError(null)
    setInlineResult(null)
    generateReviewMutation.mutate(period, {
      onSuccess: (data) => {
        setInlineResult(data)
        setTab('reviews')
        track('review_generated', { status: 'success', period })
      },
      onError: (error) => {
        setSummaryError(error instanceof Error ? error.message : 'Failed to generate review')
        track('review_generated', { status: 'failure', period })
      },
    })
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-5 px-5 py-6 sm:px-8">
        <PageHeader
          title="Review"
          description="A cited reflection of what you captured, compared with the period before."
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <div className="border-line bg-surface-muted flex rounded-lg border p-0.5">
                {(['week', 'month'] as const).map((option) => (
                  <button
                    key={option}
                    type="button"
                    onClick={() => setPeriod(option)}
                    aria-pressed={period === option}
                    className={
                      period === option
                        ? 'bg-surface text-ink rounded-md px-3 py-1.5 text-xs font-medium shadow-sm'
                        : 'text-ink-subtle hover:text-ink rounded-md px-3 py-1.5 text-xs font-medium'
                    }
                  >
                    {option === 'week' ? 'Last 7 days' : 'Last 30 days'}
                  </button>
                ))}
              </div>
              <Button variant="outline" size="sm" onClick={openAsk}>
                <MessageSquare />
                Ask
              </Button>
              <Button
                size="sm"
                onClick={handleGenerateReview}
                loading={generateReviewMutation.isPending}
              >
                Generate review
              </Button>
            </div>
          }
        />

        {summaryError && (
          <Alert variant="destructive">
            <AlertDescription className="flex items-center justify-between">
              <span>{summaryError}</span>
              <button
                onClick={() => setSummaryError(null)}
                className="text-destructive hover:text-destructive text-sm font-medium"
              >
                Dismiss
              </button>
            </AlertDescription>
          </Alert>
        )}

        {deleteError && (
          <Alert variant="destructive">
            <AlertDescription className="flex items-center justify-between">
              <span>{deleteError}</span>
              <button
                onClick={() => setDeleteError(null)}
                className="text-destructive hover:text-destructive text-sm font-medium"
              >
                Dismiss
              </button>
            </AlertDescription>
          </Alert>
        )}

        {inlineResult && (
          <DetailCard>
            <DetailCardHeader
              title={inlineResult.headline || 'New review'}
              subtitle={
                inlineResult.start && inlineResult.end
                  ? `${inlineResult.start} to ${inlineResult.end}`
                  : 'Generated just now'
              }
              action={
                <Button variant="ghost" size="xs" onClick={() => setInlineResult(null)}>
                  Dismiss
                </Button>
              }
            />
            <div className="border-line space-y-4 border-t px-4 py-4">
              <AnswerMarkdown
                markdown={inlineResult.summary}
                sources={inlineSources}
                onOpenSource={openReviewSource}
              />
              <ReviewSections
                review={{
                  headline: inlineResult.headline,
                  summary: inlineResult.summary,
                  themes: inlineResult.themes,
                  changes: inlineResult.changes,
                  openLoops: inlineResult.open_loops,
                  suggestions: inlineResult.suggestions,
                  sources: inlineResult.sources,
                  period: inlineResult.period,
                  start: inlineResult.start,
                  end: inlineResult.end,
                }}
                sources={inlineSources}
                onOpenSource={openReviewSource}
              />
            </div>
          </DetailCard>
        )}

        <Tabs value={tab} onValueChange={(v) => setTab(v as TabKey)}>
          <TabsList>
            <TabsTrigger value="reviews">Reviews</TabsTrigger>
            <TabsTrigger value="ask">Questions</TabsTrigger>
          </TabsList>
        </Tabs>

        {tab === 'reviews' ? (
          <DigestList
            digests={digests}
            total={digestsTotal}
            isLoading={digestsLoading}
            error={digestsError}
            hasMore={hasMoreDigests}
            isLoadingMore={isLoadingMoreDigests}
            onLoadMore={() => setDigestPages((page) => page + 1)}
            onSelect={setSelectedDigest}
          />
        ) : (
          <AskHistoryList
            items={askItems}
            total={askTotal}
            isLoading={askLoading}
            error={askError}
            hasMore={hasMoreAsk}
            isLoadingMore={isLoadingMoreAsk}
            onLoadMore={() => setAskPages((page) => page + 1)}
            onSelect={setSelectedAsk}
          />
        )}
      </div>

      <SlideOver
        isOpen={!!selectedDigest}
        onClose={() => setSelectedDigest(null)}
        title={normalizedDigest?.period === 'month' ? 'Monthly review' : 'Weekly review'}
        width="max-w-2xl"
      >
        {selectedDigest && (
          <div className="space-y-4 pb-2">
            <div className="text-ink-subtle text-xs">
              {formatDateTime(selectedDigest.created_at)}
              {normalizedDigest?.start && normalizedDigest?.end
                ? ` · ${normalizedDigest.start} to ${normalizedDigest.end}`
                : ''}
            </div>
            {normalizedDigest?.headline ? (
              <h2 className="text-ink text-xl font-semibold tracking-tight">
                {normalizedDigest.headline}
              </h2>
            ) : null}
            {normalizedDigest?.summary ? (
              <AnswerMarkdown
                markdown={normalizedDigest.summary}
                sources={reviewSources}
                onOpenSource={openReviewSource}
              />
            ) : (
              <div className="text-ink text-15 leading-7 whitespace-pre-wrap">
                {digestFallbackText(selectedDigest.content)}
              </div>
            )}

            <ReviewSections
              review={normalizedDigest}
              sources={reviewSources}
              onOpenSource={openReviewSource}
            />

            {normalizedDigest?.sources?.length ? (
              <DetailSection label="Sources">
                <div className="space-y-1.5">
                  {normalizedDigest.sources.map((source, index) => (
                    <button
                      key={source.source_id}
                      onClick={() => openReviewSource(source.source_id)}
                      aria-label={`Open source ${index + 1}: ${source.title}`}
                      className="border-line bg-surface hover:border-line-strong hover:shadow-card focus-visible:ring-ring w-full rounded-xl border p-3 text-left transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:outline-none"
                    >
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-ink truncate text-13 font-medium">
                            {source.title}
                          </div>
                          <div className="text-ink-subtle mt-0.5 text-2xs">
                            {source.kind}
                            {source.date || source.updated_at
                              ? ` · ${source.date ?? source.updated_at?.slice(0, 10)}`
                              : ''}
                          </div>
                        </div>
                        <ChevronRight className="text-ink-subtle size-4 shrink-0" aria-hidden />
                      </div>
                    </button>
                  ))}
                </div>
              </DetailSection>
            ) : null}

            <div className="border-line border-t pt-4">
              <Button
                variant="ghost"
                size="sm"
                className="text-destructive hover:bg-destructive/8 hover:text-destructive"
                onClick={() => setPendingDelete({ kind: 'digest', id: selectedDigest.id })}
              >
                <Trash2 />
                Delete review
              </Button>
            </div>
          </div>
        )}
      </SlideOver>

      <SlideOver
        isOpen={!!selectedAsk}
        onClose={() => setSelectedAsk(null)}
        title="Ask History"
        width="max-w-2xl"
      >
        {selectedAsk && (
          <div className="space-y-4 pb-2">
            <div className="text-ink-subtle text-xs">{formatDateTime(selectedAsk.created_at)}</div>
            <Callout tone="brand" label="Question">
              <p className="text-13 leading-5">{selectedAsk.query}</p>
            </Callout>
            <AnswerMarkdown
              markdown={selectedAsk.answer_markdown}
              sources={askCitationSources}
              onOpenSource={openHistoryCitation}
            />

            {parsedAsk?.cited?.length ? (
              <DetailSection label="Cited notes">
                <div className="space-y-1.5">
                  {parsedAsk.cited.map((nid, index) => {
                    const noteId = nid.replace(/^note:/i, '')
                    const title = citedNoteTitles.get(noteId)
                    return (
                      <button
                        key={nid}
                        onClick={() => void openSourceNote(noteId)}
                        aria-label={`Open source ${index + 1}: ${title ?? `Note ${noteId.slice(0, 8)}`}`}
                        className="border-line bg-surface hover:border-line-strong hover:shadow-card focus-visible:ring-ring w-full rounded-xl border p-3 text-left transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:outline-none"
                      >
                        <div className="flex items-center justify-between gap-3">
                          <div className="flex min-w-0 items-center gap-2.5">
                            <span className="bg-surface-muted text-ink-subtle grid size-5 shrink-0 place-items-center rounded text-3xs font-semibold">
                              {index + 1}
                            </span>
                            <div className="min-w-0">
                              <div className="text-ink truncate text-13 font-medium">
                                {title || `Note ${noteId.slice(0, 8)}`}
                              </div>
                              <div className="text-ink-subtle mt-0.5 text-2xs">
                                matched your question
                              </div>
                            </div>
                          </div>
                          <ChevronRight className="text-ink-subtle size-4 shrink-0" aria-hidden />
                        </div>
                      </button>
                    )
                  })}
                </div>
              </DetailSection>
            ) : null}

            <div className="border-line border-t pt-4">
              <Button
                variant="ghost"
                size="sm"
                className="text-destructive hover:bg-destructive/8 hover:text-destructive"
                onClick={() => setPendingDelete({ kind: 'ask', id: selectedAsk.id })}
              >
                <Trash2 />
                Delete ask history item
              </Button>
            </div>
          </div>
        )}
      </SlideOver>

      <SlideOver
        isOpen={!!selectedSourceNote || isLoadingSourceNote}
        onClose={requestCloseSourceNote}
        title="Source Note"
        width="max-w-xl"
      >
        {isLoadingSourceNote ? (
          <div className="text-ink-muted py-10 text-sm">Loading note…</div>
        ) : sourceNoteError ? (
          <p className="text-destructive py-6 text-13">{sourceNoteError}</p>
        ) : selectedSourceNote ? (
          <NoteDetail
            note={selectedSourceNote}
            view={
              selectedSourceNote.deleted_at
                ? 'trash'
                : selectedSourceNote.archived_at
                  ? 'archived'
                  : 'active'
            }
            onDirtyChange={setSourceNoteDirty}
          />
        ) : null}
      </SlideOver>

      <ConfirmDialog
        open={confirmDiscardSource}
        onOpenChange={setConfirmDiscardSource}
        title="Discard unsaved changes?"
        description="Your edits to this source note have not been saved."
        confirmLabel="Discard"
        cancelLabel="Keep editing"
        variant="destructive"
        onConfirm={() => {
          setSourceNoteDirty(false)
          setConfirmDiscardSource(false)
          closeSourceNote()
        }}
      />

      <ConfirmDialog
        open={!!pendingDelete}
        onOpenChange={(open) => {
          if (!open) setPendingDelete(null)
        }}
        title={pendingDelete?.kind === 'digest' ? 'Delete this review?' : 'Delete this question?'}
        description={
          pendingDelete?.kind === 'digest'
            ? 'This removes the review from your history. It cannot be undone.'
            : 'This removes the question and answer from your Ask history. It cannot be undone.'
        }
        confirmLabel="Delete"
        variant="destructive"
        pending={deleteDigestMutation.isPending || deleteAskMutation.isPending}
        onConfirm={handleConfirmDelete}
      />
    </div>
  )
}

function ReviewSections({
  review,
  sources,
  onOpenSource,
}: {
  review: NormalizedReview | null
  sources: CitationSource[]
  onOpenSource: (sourceId: string) => void
}) {
  if (!review) return null
  const sections = [
    { label: 'Themes', items: review.themes },
    { label: 'What changed', items: review.changes },
    { label: 'Open loops', items: review.openLoops },
    { label: 'Worth considering', items: review.suggestions },
  ].filter((section) => section.items.length > 0)

  if (!sections.length) return null

  return (
    <>
      {sections.map((section) => (
        <DetailSection key={section.label} label={section.label}>
          <ul className="text-ink-muted list-disc space-y-1 pl-5 text-13 leading-5">
            {section.items.map((item, index) => (
              <li key={`${section.label}-${index}`}>
                <AnswerMarkdown
                  markdown={item}
                  sources={sources}
                  onOpenSource={onOpenSource}
                  className="text-13 leading-5"
                />
              </li>
            ))}
          </ul>
        </DetailSection>
      ))}
    </>
  )
}

function DigestList(props: {
  digests: DigestHistoryItem[]
  total?: number
  isLoading: boolean
  error: unknown
  hasMore: boolean
  isLoadingMore: boolean
  onLoadMore: () => void
  onSelect: (d: DigestHistoryItem) => void
}) {
  if (props.isLoading) {
    return <div className="text-ink-subtle py-6 text-13">Loading reviews…</div>
  }
  if (props.error) {
    return <div className="text-destructive py-6 text-13">Failed to load reviews</div>
  }
  if (!props.digests.length) {
    return (
      <div className="border-line bg-surface-muted/30 rounded-xl border border-dashed px-4 py-8 text-center">
        <p className="text-ink text-13 font-medium">No reviews yet</p>
        <p className="text-ink-subtle mt-1 text-xs">
          Generate a review to see what you captured and what changed.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {props.digests.map((d) => {
        const parsed = normalizeDigest(parseDigestContent(d.content))
        const title = digestTitle(d)
        const themes = parsed?.themes?.filter(Boolean).slice(0, 3) ?? []

        return (
          <button
            key={d.id}
            onClick={() => props.onSelect(d)}
            className="border-line bg-surface hover:border-line-strong hover:shadow-card focus-visible:ring-ring w-full rounded-xl border p-3 text-left transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:outline-none"
          >
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-ink line-clamp-1 text-13 font-medium">{title}</div>
                <div className="text-ink-subtle mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-2xs">
                  <span>{formatDateTime(d.created_at)}</span>
                  {themes.map((theme) => (
                    <span key={theme}>#{theme}</span>
                  ))}
                </div>
              </div>
              <ChevronRight className="text-ink-subtle size-4 shrink-0" aria-hidden />
            </div>
          </button>
        )
      })}

      <div className="flex items-center justify-between gap-3 pt-1">
        <span className="text-ink-subtle text-2xs">
          Showing {props.digests.length}
          {props.total && props.total > props.digests.length ? ` of ${props.total}` : ''} review
          {props.digests.length === 1 ? '' : 's'}
        </span>
        {props.hasMore && (
          <Button
            variant="ghost"
            size="xs"
            onClick={props.onLoadMore}
            loading={props.isLoadingMore}
          >
            Load more
          </Button>
        )}
      </div>
    </div>
  )
}

function AskHistoryList(props: {
  items: AskHistoryItem[]
  total?: number
  isLoading: boolean
  error: unknown
  hasMore?: boolean
  isLoadingMore?: boolean
  onLoadMore?: () => void
  onSelect: (d: AskHistoryItem) => void
}) {
  if (props.isLoading) {
    return <div className="text-ink-subtle py-6 text-13">Loading ask history…</div>
  }
  if (props.error) {
    return <div className="text-destructive py-6 text-13">Failed to load ask history</div>
  }
  if (!props.items.length) {
    return (
      <div className="border-line bg-surface-muted/30 rounded-xl border border-dashed px-4 py-8 text-center">
        <p className="text-ink text-13 font-medium">No questions yet</p>
        <p className="text-ink-subtle mt-1 text-xs">
          Ask a question from the header or command palette and it will show up here.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {props.items.map((d) => (
        <button
          key={d.id}
          onClick={() => props.onSelect(d)}
          className="border-line bg-surface hover:border-line-strong hover:shadow-card focus-visible:ring-ring w-full rounded-xl border p-3 text-left transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:outline-none"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-ink truncate text-13 font-medium">{d.query}</div>
              <div className="text-ink-subtle mt-0.5 text-2xs">{formatDateTime(d.created_at)}</div>
            </div>
            <ChevronRight className="text-ink-subtle size-4 shrink-0" aria-hidden />
          </div>
        </button>
      ))}

      <div className="flex items-center justify-between gap-3 pt-1">
        <span className="text-ink-subtle text-2xs">
          Showing {props.items.length}
          {props.total && props.total > props.items.length ? ` of ${props.total}` : ''} question
          {props.items.length === 1 ? '' : 's'}
        </span>
        {props.hasMore && props.onLoadMore && (
          <Button
            variant="ghost"
            size="xs"
            onClick={props.onLoadMore}
            loading={props.isLoadingMore}
          >
            Load more
          </Button>
        )}
      </div>
    </div>
  )
}
