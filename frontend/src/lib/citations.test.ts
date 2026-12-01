import { describe, expect, it } from 'vitest'

import {
  answerClipboardText,
  citationIndexMap,
  decorateCitations,
  extractCitationIds,
  parseCitationHref,
  stripCitationMarkers,
  type CitationSource,
} from './citations'

const SOURCES: CitationSource[] = [
  { sourceId: 'note:11111111-1111-1111-1111-111111111111', title: 'Girlfriend' },
  { sourceId: 'note:22222222-2222-2222-2222-222222222222', title: 'Love note' },
]

describe('decorateCitations', () => {
  it('turns CJK-bracket markers into numbered source links', () => {
    const markdown = 'Your girlfriend is Asta.【note:11111111-1111-1111-1111-111111111111】'
    expect(decorateCitations(markdown, SOURCES)).toBe(
      'Your girlfriend is Asta.[1](citation:note%3A11111111-1111-1111-1111-111111111111)'
    )
  })

  it('supports double- and single-bracket markers', () => {
    const markdown =
      'One [[note:11111111-1111-1111-1111-111111111111]] and two [note:22222222-2222-2222-2222-222222222222].'
    expect(decorateCitations(markdown, SOURCES)).toBe(
      'One [1](citation:note%3A11111111-1111-1111-1111-111111111111) and two ' +
        '[2](citation:note%3A22222222-2222-2222-2222-222222222222).'
    )
  })

  it('still links a source that is not in the returned list', () => {
    const markdown = 'Claim.【note:33333333-3333-3333-3333-333333333333】'
    expect(decorateCitations(markdown, SOURCES)).toBe(
      'Claim.[•](citation:note%3A33333333-3333-3333-3333-333333333333)'
    )
  })

  it('leaves code blocks and inline code alone', () => {
    const markdown = [
      'Inline `【note:11111111-1111-1111-1111-111111111111】` stays.',
      '```',
      'const id = "【note:11111111-1111-1111-1111-111111111111】"',
      '```',
    ].join('\n')

    expect(decorateCitations(markdown, SOURCES)).toBe(markdown)
  })
})

describe('stripCitationMarkers', () => {
  it('removes markers and tidies the punctuation they leave behind', () => {
    const markdown = 'She is Asta .【note:11111111-1111-1111-1111-111111111111】'
    expect(stripCitationMarkers(markdown)).toBe('She is Asta.')
  })
})

describe('extractCitationIds', () => {
  it('returns first-seen unique IDs in order', () => {
    const markdown =
      'A【note:11111111-1111-1111-1111-111111111111】 B [[meal:9]] ' +
      'C[note:11111111-1111-1111-1111-111111111111] D【vinyl:7】'
    expect(extractCitationIds(markdown)).toEqual([
      'note:11111111-1111-1111-1111-111111111111',
      'meal:9',
      'vinyl:7',
    ])
  })
})

describe('citation helpers', () => {
  it('numbers sources in list order', () => {
    const index = citationIndexMap(SOURCES)
    expect(index.get('note:11111111-1111-1111-1111-111111111111')).toBe(1)
    expect(index.get('note:22222222-2222-2222-2222-222222222222')).toBe(2)
  })

  it('parses only internal citation links', () => {
    expect(parseCitationHref('citation:note%3Aabc')).toBe('note:abc')
    expect(parseCitationHref('https://example.com')).toBeNull()
    expect(parseCitationHref('citation:%E0%A4%A')).toBeNull()
  })

  it('builds clipboard text with only the inline-cited sources', () => {
    const text = answerClipboardText(
      'She is Asta.【note:11111111-1111-1111-1111-111111111111】',
      SOURCES
    )
    expect(text).toBe('She is Asta.\n\nSources:\n1. Girlfriend')
  })

  it('falls back to every source when no markers exist', () => {
    expect(answerClipboardText('A short answer.', SOURCES)).toBe(
      'A short answer.\n\nSources:\n1. Girlfriend\n2. Love note'
    )
  })
})
