/**
 * Inline citation markers for AI answers.
 *
 * Models tend to cite sources in whatever notation they have seen: `【note:id】`,
 * `[[note:id]]`, `[note:id]`, sometimes with a meal or vinyl ID instead. Raw
 * markers read like broken markup, so we rewrite them into numbered links that
 * the answer renderer turns into clickable chips pointing at the source.
 */

export type CitationKind = 'note' | 'meal' | 'vinyl'

export interface CitationSource {
  /** Canonical ID, e.g. `note:12b375e6-…`. */
  sourceId: string
  title: string
  kind?: CitationKind | string
}

const KINDS = 'note|meal|vinyl'

/**
 * Matches the citation spellings we have seen in model output:
 * - `【note:<id>】` (CJK brackets, the most common)
 * - `[[note:<id>]]`
 * - `[note:<id>]`
 * The double-bracket alternative comes first so it wins over the single one.
 */
const MARKER_SOURCE =
  String.raw`【\s*((?:${KINDS}):[^】\s]+?)\s*】` +
  String.raw`|\[\[\s*((?:${KINDS}):[^\]\s]+?)\s*\]\]` +
  String.raw`|\[((?:${KINDS}):[^\]\s]+?)\]`

function markerPattern(): RegExp {
  return new RegExp(MARKER_SOURCE, 'gi')
}

/** Link prefix used internally; never navigated to directly. */
const CITATION_SCHEME = 'citation:'

/**
 * Apply `transform` to prose only, leaving fenced code blocks and inline code
 * untouched so a literal `note:id` in a code sample is not rewritten.
 */
function transformProse(markdown: string, transform: (segment: string) => string): string {
  let inFence = false
  return markdown
    .split('\n')
    .map((line) => {
      if (/^\s*(```|~~~)/.test(line)) {
        inFence = !inFence
        return line
      }
      if (inFence) return line
      return line
        .split(/(`[^`]*`)/)
        .map((part, index) => (index % 2 === 1 ? part : transform(part)))
        .join('')
    })
    .join('\n')
}

/** 1-based position of each source in the order the UI lists them. */
export function citationIndexMap(sources: CitationSource[]): Map<string, number> {
  const index = new Map<string, number>()
  sources.forEach((source, position) => {
    const key = source.sourceId.toLowerCase()
    if (!index.has(key)) index.set(key, position + 1)
  })
  return index
}

/**
 * Rewrite every inline marker into a `[n](citation:<id>)` link. Markers whose
 * source is not in `sources` still link, but render a neutral dot instead of a
 * number.
 */
export function decorateCitations(markdown: string, sources: CitationSource[] = []): string {
  if (!markdown) return ''
  const index = citationIndexMap(sources)
  return transformProse(markdown, (segment) =>
    segment.replace(markerPattern(), (match, cjk, double, single) => {
      const sourceId: string | undefined = cjk ?? double ?? single
      if (!sourceId) return match
      const position = index.get(sourceId.toLowerCase())
      const label = position ? String(position) : '•'
      return `[${label}](${CITATION_SCHEME}${encodeURIComponent(sourceId)})`
    })
  )
}

/** Remove citation markers for plain-text output such as clipboard copies. */
export function stripCitationMarkers(markdown: string): string {
  if (!markdown) return ''
  return transformProse(markdown, (segment) =>
    segment
      .replace(markerPattern(), '')
      .replace(/[ \t]+([.,;:!?])/g, '$1')
      .replace(/[ \t]{2,}/g, ' ')
  )
}

/** Ordered, de-duplicated source IDs referenced inline in an answer. */
export function extractCitationIds(markdown: string): string[] {
  if (!markdown) return []
  const ids: string[] = []
  transformProse(markdown, (segment) => {
    for (const match of segment.matchAll(markerPattern())) {
      const sourceId = match[1] ?? match[2] ?? match[3]
      if (sourceId && !ids.some((id) => id.toLowerCase() === sourceId.toLowerCase())) {
        ids.push(sourceId)
      }
    }
    return segment
  })
  return ids
}

/** Decode the internal `citation:` href produced by {@link decorateCitations}. */
export function parseCitationHref(href: string | undefined): string | null {
  if (!href || !href.startsWith(CITATION_SCHEME)) return null
  try {
    return decodeURIComponent(href.slice(CITATION_SCHEME.length))
  } catch {
    return null
  }
}

/**
 * Clipboard text: prose with markers removed, followed by a numbered source
 * list so the citations survive outside the app. Only inline-cited sources are
 * listed, keeping their numbers from the answer.
 */
export function answerClipboardText(markdown: string, sources: CitationSource[]): string {
  const body = stripCitationMarkers(markdown).trim()
  if (sources.length === 0) return body

  const index = citationIndexMap(sources)
  const cited = extractCitationIds(markdown)
    .map((sourceId) => {
      const position = index.get(sourceId.toLowerCase())
      return position ? { position, source: sources[position - 1] } : null
    })
    .filter((entry): entry is { position: number; source: CitationSource } => entry !== null)

  const entries =
    cited.length > 0
      ? cited.sort((a, b) => a.position - b.position)
      : sources.map((source, position) => ({ position: position + 1, source }))

  const lines = entries.map((entry) => `${entry.position}. ${entry.source.title}`)
  return `${body}\n\nSources:\n${lines.join('\n')}`
}
