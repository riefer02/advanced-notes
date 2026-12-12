import { ChevronRight } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { formatDateTime } from '../../lib/format'
import { digestTitle, flattenMarkdown, normalizeDigest, parseDigestContent } from '../../lib/review'
import type { AskHistoryItem, DigestHistoryItem } from '../../lib/api'

export function DigestList(props: {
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
        const themes =
          parsed?.themes
            ?.map(flattenMarkdown)
            .filter((theme) => theme.length > 0 && theme.length <= 32)
            .slice(0, 3) ?? []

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
                  <span>
                    {parsed?.kind === 'legacy' ? 'Summary · ' : ''}
                    {formatDateTime(d.created_at)}
                  </span>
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

export function AskHistoryList(props: {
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
