import { useMemo } from 'react'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'

import { cn } from '@/lib/utils'
import {
  citationIndexMap,
  decorateCitations,
  parseCitationHref,
  type CitationSource,
} from '@/lib/citations'

/**
 * Render an AI answer whose inline citations are clickable chips.
 *
 * Markers such as `【note:<id>】` become a numbered superscript that matches the
 * source list below the answer; clicking one opens that source.
 */
export function AnswerMarkdown({
  markdown,
  sources = [],
  onOpenSource,
  className,
}: {
  markdown: string
  sources?: CitationSource[]
  onOpenSource?: (sourceId: string) => void
  className?: string
}) {
  const sourceById = useMemo(
    () => new Map(sources.map((source) => [source.sourceId.toLowerCase(), source])),
    [sources]
  )
  const index = useMemo(() => citationIndexMap(sources), [sources])
  const decorated = useMemo(() => decorateCitations(markdown, sources), [markdown, sources])

  return (
    <div className={cn('markdown', className)}>
      <ReactMarkdown
        urlTransform={(url) => (parseCitationHref(url) ? url : defaultUrlTransform(url))}
        components={{
          a: ({ href, children, node, ...props }) => {
            void node
            const sourceId = parseCitationHref(href)
            if (!sourceId) {
              return (
                <a href={href} {...props}>
                  {children}
                </a>
              )
            }

            const position = index.get(sourceId.toLowerCase())
            const source = sourceById.get(sourceId.toLowerCase())
            const label = position
              ? `Source ${position}${source ? `: ${source.title}` : ''}`
              : `Source ${sourceId}`

            if (!onOpenSource) {
              return <span className="citation-chip">{children}</span>
            }
            return (
              <button
                type="button"
                onClick={() => onOpenSource(sourceId)}
                title={label}
                aria-label={`Open ${label}`}
                className="citation-chip focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none"
              >
                {children}
              </button>
            )
          },
        }}
      >
        {decorated}
      </ReactMarkdown>
    </div>
  )
}
