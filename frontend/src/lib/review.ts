import type { DigestHistoryItem } from './api'

export interface ReviewSource {
  source_id: string
  kind: string
  title: string
  date?: string | null
  updated_at?: string
}

export interface DigestContent {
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
    cited_source_ids?: string[]
  }
  sources?: ReviewSource[]
}

export interface NormalizedReview {
  kind: 'review' | 'legacy'
  headline: string
  summary: string
  themes: string[]
  changes: string[]
  openLoops: string[]
  suggestions: string[]
  sources: ReviewSource[]
  citedSourceIds: string[]
  period?: 'week' | 'month'
  start?: string
  end?: string
}

export function normalizeDigest(parsed: DigestContent | null): NormalizedReview | null {
  if (!parsed) return null
  if (parsed.review) {
    const headline =
      flattenMarkdown(parsed.review.headline ?? '') ||
      firstSentence(parsed.review.summary ?? '') ||
      'Review'
    return {
      kind: 'review',
      headline,
      summary: parsed.review.summary ?? '',
      themes: parsed.review.themes ?? [],
      changes: parsed.review.changes ?? [],
      openLoops: parsed.review.open_loops ?? [],
      suggestions: parsed.review.suggestions ?? [],
      sources: parsed.sources ?? [],
      citedSourceIds: parsed.review.cited_source_ids ?? [],
      period: parsed.period,
      start: parsed.start,
      end: parsed.end,
    }
  }
  const summary = stripLeadingSummary(parsed.summary ?? '')
  return {
    kind: 'legacy',
    headline: summary ? firstSentence(summary) : 'Summary',
    summary,
    themes: parsed.key_themes ?? [],
    changes: [],
    openLoops: [],
    suggestions: parsed.action_items ?? [],
    sources: parsed.sources ?? [],
    citedSourceIds: [],
  }
}

/** Old digests begin with a "Summary" heading; it duplicates the row label. */
function stripLeadingSummary(text: string): string {
  return text.replace(/^\s*#*\s*Summary\s*[:.-]?\s*/i, '').trim()
}

export function parseDigestContent(content: string): DigestContent | null {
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
export function flattenMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\[\[[^\]]+\]\]/g, '')
    .replace(/【[^】]+】/g, '')
    .replace(/\s+([.,!?;:])/g, '$1')
    .replace(/[#>*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

export function firstSentence(text: string): string {
  const flat = flattenMarkdown(text)
  if (!flat) return ''
  const match = flat.match(/^(.+?[.!?])(\s|$)/)
  const sentence = match ? match[1] : flat
  return sentence.length > 140 ? `${sentence.slice(0, 137).trimEnd()}…` : sentence
}

/** Malformed/partial JSON should not reach the drawer as punctuation soup. */
export function digestFallbackText(content: string): string {
  const trimmed = content.trim()
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    return trimmed
      .replace(/[{}[\]"]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
  }
  return content
}

export function digestTitle(digest: DigestHistoryItem): string {
  const parsed = normalizeDigest(parseDigestContent(digest.content))
  if (parsed?.headline) return parsed.headline
  return firstSentence(digestFallbackText(digest.content)) || 'Review'
}
