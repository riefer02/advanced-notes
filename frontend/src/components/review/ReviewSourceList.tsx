import { ChevronRight } from 'lucide-react'

import { DetailSection } from '@/components/ui/detail'

interface SourceLike {
  source_id: string
  kind: string
  title: string
  date?: string | null
  updated_at?: string
}

export function ReviewSourceList({
  sources,
  citedSourceIds,
  onOpenSource,
  limit,
}: {
  sources: SourceLike[]
  citedSourceIds?: string[]
  onOpenSource: (sourceId: string) => void
  limit?: number
}) {
  const cited = citedSourceIds?.length ? new Set(citedSourceIds) : null
  const visible = sources.filter((source) => !cited || cited.has(source.source_id)).slice(0, limit)

  if (!visible.length) return null

  return (
    <DetailSection label="Sources">
      <div className="space-y-1.5">
        {visible.map((source, index) => (
          <button
            key={source.source_id}
            onClick={() => onOpenSource(source.source_id)}
            aria-label={`Open source ${index + 1}: ${source.title}`}
            className="border-line bg-surface hover:border-line-strong hover:shadow-card focus-visible:ring-ring w-full rounded-xl border p-3 text-left transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:outline-none"
          >
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-ink truncate text-13 font-medium">{source.title}</div>
                <div className="text-ink-subtle mt-0.5 text-2xs">
                  {source.kind === 'vinyl'
                    ? 'Record'
                    : source.kind.charAt(0).toUpperCase() + source.kind.slice(1)}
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
  )
}
