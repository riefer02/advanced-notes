import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { AdminPage } from './admin'

const mock = vi.hoisted(() => ({
  userId: 'admin',
  reports: vi.fn(async () => ({ reports: [] })),
}))

vi.mock('@clerk/react', () => ({
  useAuth: () => ({ userId: mock.userId }),
  useClerk: () => ({
    get session() {
      const id = mock.userId
      return { id, user: { id }, getToken: async () => id }
    },
  }),
}))

vi.mock('@tanstack/react-router', () => ({ createFileRoute: () => () => ({}) }))

vi.mock('../lib/api', () => ({
  fetchOpsSummary: async (token: string) => {
    if (token !== 'admin') throw new Error('Forbidden')
    return {
      environment: 'staging',
      database: { ok: true },
      errors: { last_hour: 0, last_24h: 0, top_24h: [] },
      worker: { last_seen_at: null, age_seconds: null, stale_after_seconds: 60 },
      problem_reports: { open: 0, last_24h: 0 },
      email: { configured: false, recipients: 0 },
      mcp_audit: { pending_revocations: 2, oldest_pending_age_seconds: 122 },
    }
  },
  fetchProblemReports: mock.reports,
  fetchOpsEvents: async () => ({ events: [] }),
  fetchAnalyticsSummary: async () => undefined,
  updateProblemReportStatus: vi.fn(),
  sendTestAlert: vi.fn(),
  retryOutbox: vi.fn(),
}))

it('clears admin state after an account switch and checks the new account before fetching reports', async () => {
  const client = new QueryClient()
  const page = () => (
    <QueryClientProvider client={client}>
      <AdminPage />
    </QueryClientProvider>
  )
  const { rerender } = render(page())
  expect(await screen.findByText('Pending MCP revocation events')).toBeInTheDocument()
  expect(screen.getByText('Oldest 2m ago')).toBeInTheDocument()
  await waitFor(() => expect(mock.reports).toHaveBeenCalledExactlyOnceWith('admin'))

  mock.userId = 'member'
  rerender(page())
  expect(screen.queryByText('Pending MCP revocation events')).not.toBeInTheDocument()
  expect(await screen.findByText('Admin access required')).toBeInTheDocument()
  expect(mock.reports).toHaveBeenCalledExactlyOnceWith('admin')
})
