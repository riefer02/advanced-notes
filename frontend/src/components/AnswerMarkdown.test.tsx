import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { AnswerMarkdown } from './AnswerMarkdown'

const SOURCES = [
  { sourceId: 'note:11111111-1111-1111-1111-111111111111', title: 'Girlfriend' },
  { sourceId: 'note:22222222-2222-2222-2222-222222222222', title: 'Love note' },
]

describe('AnswerMarkdown', () => {
  it('renders an inline citation as a numbered button that opens the source', () => {
    const onOpenSource = vi.fn()
    render(
      <AnswerMarkdown
        markdown="Your girlfriend is Asta.【note:11111111-1111-1111-1111-111111111111】"
        sources={SOURCES}
        onOpenSource={onOpenSource}
      />
    )

    const chip = screen.getByRole('button', { name: 'Open Source 1: Girlfriend' })
    expect(chip).toHaveTextContent('1')
    expect(screen.queryByText(/【/)).not.toBeInTheDocument()

    fireEvent.click(chip)
    expect(onOpenSource).toHaveBeenCalledWith('note:11111111-1111-1111-1111-111111111111')
  })

  it('leaves ordinary links as links', () => {
    render(<AnswerMarkdown markdown="See [the docs](https://example.com)." />)
    expect(screen.getByRole('link', { name: 'the docs' })).toHaveAttribute(
      'href',
      'https://example.com'
    )
  })
})
