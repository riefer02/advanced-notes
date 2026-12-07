import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { McpTokensCard } from './McpTokensCard'

const mock = vi.hoisted(() => ({
  userId: 'alice',
  getToken: vi.fn(async () => 'fresh-clerk-session'),
  issue: vi.fn(async () => ({ secret: 'test-one-time-credential' })),
}))

vi.mock('@clerk/clerk-react', () => ({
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
}))

it('keeps the issued credential out of the query cache and clears it on account switch', async () => {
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
