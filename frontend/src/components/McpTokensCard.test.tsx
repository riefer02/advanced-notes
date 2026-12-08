import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { McpTokensCard } from './McpTokensCard'

const mock = vi.hoisted(() => ({
  userId: 'alice',
  getToken: vi.fn(async () => 'fresh-clerk-session'),
  issue: vi.fn(async () => ({ secret: 'test-one-time-credential' })),
  activity: vi.fn(),
}))

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children, search }: { children: string; search: { note: string } }) => (
    <a href={`/notes?note=${search.note}`}>{children}</a>
  ),
}))

vi.mock('@clerk/react', () => ({
  useAuth: () => ({ userId: mock.userId }),
  useClerk: () => ({
    get session() {
      return { id: mock.userId, user: { id: mock.userId }, getToken: mock.getToken }
    },
  }),
  useReverification: <T,>(action: T) => action,
}))

vi.mock('@/lib/api/mcpTokens', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api/mcpTokens')>()),
  fetchMcpTokens: vi.fn(async () => ({
    resource: 'https://mcp.example.test/mcp',
    can_create: true,
    tokens: [],
  })),
  issueMcpToken: mock.issue,
  fetchMcpActivity: mock.activity,
}))

it('keeps the issued credential out of the query cache and clears it on account switch', async () => {
  mock.activity.mockResolvedValue({ events: [], next_cursor: null })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const card = () => (
    <QueryClientProvider client={client}>
      <McpTokensCard />
    </QueryClientProvider>
  )
  const { rerender } = render(card())
  fireEvent.click(await screen.findByRole('button', { name: 'Create token' }))
  const form = within(screen.getByRole('dialog', { name: 'Create a personal access token' }))
  fireEvent.change(form.getByLabelText('Label'), { target: { value: 'Test script' } })
  fireEvent.click(form.getByRole('button', { name: 'Create token' }))

  expect(await screen.findByLabelText('Personal access token')).toHaveValue(
    'test-one-time-credential'
  )
  expect(mock.getToken).toHaveBeenCalledWith({ skipCache: true })
  expect(mock.issue).toHaveBeenCalledWith(
    { label: 'Test script', scopes: ['notes:read'], expires_in_days: 30 },
    'fresh-clerk-session'
  )
  // Activity stays collapsed and is not fetched until the user opens it.
  expect(mock.activity).not.toHaveBeenCalled()
  expect(
    JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((query) => query.state.data)
    )
  ).not.toContain('test-one-time-credential')

  mock.userId = 'bob'
  rerender(card())
  await waitFor(() =>
    expect(screen.queryByLabelText('Personal access token')).not.toBeInTheDocument()
  )
  mock.userId = 'alice'
  rerender(card())
  expect(screen.queryByLabelText('Personal access token')).not.toBeInTheDocument()
})

it('pages through account activity, links notes, and clears the previous account', async () => {
  mock.activity.mockReset()
  const original = {
    id: 'edit-original',
    occurred_at: '2026-12-07T12:00:00Z',
    action: 'update',
    outcome: 'changed',
    credential_type: 'pat',
    credential_id: 'opaque-credential',
    note_id: 'example-note',
    original_event_id: null,
  }
  mock.activity.mockImplementation(async (_authToken: string, cursor: string | undefined) => {
    if (mock.userId === 'bob') return { events: [], next_cursor: null }
    if (cursor)
      return {
        events: [
          {
            ...original,
            id: 'issue-older',
            action: 'issue_token',
            outcome: 'succeeded',
            note_id: null,
          },
        ],
        next_cursor: null,
      }
    return {
      events: [
        { ...original, id: 'edit-replay', outcome: 'replayed', original_event_id: original.id },
        original,
      ],
      next_cursor: 'older-cursor',
    }
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const card = () => (
    <QueryClientProvider client={client}>
      <McpTokensCard />
    </QueryClientProvider>
  )
  const { rerender } = render(card())

  // Activity is collapsed: opening it is what loads the history.
  expect(mock.activity).not.toHaveBeenCalled()
  fireEvent.click(await screen.findByRole('button', { name: /Activity/ }))
  expect((await screen.findAllByRole('link', { name: /Open note/ }))[0]).toHaveAttribute(
    'href',
    '/notes?note=example-note'
  )
  expect(screen.queryByText('opaque-credential')).not.toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: 'Older activity' }))
  expect(await screen.findByText('Token created')).toBeInTheDocument()
  expect(mock.activity).toHaveBeenCalledWith('fresh-clerk-session', 'older-cursor')
  fireEvent.click(screen.getByRole('button', { name: 'Latest activity' }))
  expect(await screen.findByText(/Duplicate/)).toBeInTheDocument()

  mock.userId = 'bob'
  rerender(card())
  expect(screen.queryByText(/Duplicate/)).not.toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: /Activity/ }))
  expect(await screen.findByText('No activity in this period.')).toBeInTheDocument()
  mock.userId = 'alice'
})
