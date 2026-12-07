import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { SearchSnippet } from './SearchSnippet'

it('renders search marks and leaves other markup as text', () => {
  const { container } = render(
    <SearchSnippet text="Read <mark>these notes</mark> about <strong>formatting</strong>." />
  )

  expect(screen.getByText('these notes').tagName).toBe('MARK')
  expect(container).toHaveTextContent('Read these notes about <strong>formatting</strong>.')
  expect(container.querySelector('strong')).toBeNull()
})
