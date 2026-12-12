import { describe, expect, it } from 'vitest'

import {
  digestTitle,
  flattenMarkdown,
  normalizeDigest,
  parseDigestContent,
  type DigestContent,
} from './review'

describe('review helpers', () => {
  it('normalizes a cited review payload', () => {
    const parsed: DigestContent = {
      kind: 'review',
      period: 'week',
      start: '2026-12-06',
      end: '2026-12-12',
      sources: [{ source_id: 'note:1', kind: 'note', title: 'A note' }],
      review: {
        headline: 'A steady week.',
        summary: 'You wrote about a run [[note:1]].',
        themes: ['movement'],
        changes: ['More walks'],
        open_loops: ['Call the dentist'],
        suggestions: ['Keep the streak'],
      },
    }

    const review = normalizeDigest(parsed)

    expect(review).toMatchObject({
      kind: 'review',
      headline: 'A steady week.',
      themes: ['movement'],
      changes: ['More walks'],
      openLoops: ['Call the dentist'],
      suggestions: ['Keep the streak'],
    })
    expect(review?.sources[0].source_id).toBe('note:1')
  })

  it('keeps legacy digests readable', () => {
    const review = normalizeDigest({
      summary: 'Summary\n\nIn recent notes, you captured three things.',
      key_themes: ['work'],
      action_items: ['Follow up'],
    })

    expect(review?.kind).toBe('legacy')
    expect(review?.headline).toBe('In recent notes, you captured three things.')
    expect(review?.summary).not.toMatch(/^Summary/)
    expect(review?.themes).toEqual(['work'])
    expect(review?.suggestions).toEqual(['Follow up'])
  })

  it('strips citation markers from list titles', () => {
    expect(flattenMarkdown('A run [[note:12b375e6]].')).toBe('A run.')
    expect(flattenMarkdown('A thought 【note:abc】.')).toBe('A thought.')
  })

  it('returns a safe title for malformed rows', () => {
    const title = digestTitle({
      id: '1',
      user_id: 'u',
      content: '{"summary": "broken',
      created_at: '2026-12-12T00:00:00',
    })
    expect(title).toBeTruthy()
    expect(title).not.toContain('{')
  })

  it('returns null for non-object JSON', () => {
    expect(parseDigestContent('[1,2]')).toBeNull()
  })
})
