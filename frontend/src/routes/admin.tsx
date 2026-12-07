import { useAuth, useClerk } from '@clerk/react'
import { createFileRoute } from '@tanstack/react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  BarChart3,
  Bug,
  FileText,
  Inbox,
  Mail,
  RefreshCw,
  RotateCw,
  ShieldCheck,
  Send,
  Server,
  TrendingUp,
  Users,
} from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader, Disclosure } from '@/components/ui/detail'
import { PageHeader } from '@/components/ui/page-header'
import { StatCard } from '@/components/ui/stat-card'
import { getAccountSessionToken } from '@/lib/account-session'
import { formatDateTime } from '../lib/format'
import {
  fetchAnalyticsSummary,
  fetchOpsEvents,
  fetchOpsSummary,
  fetchProblemReports,
  retryOutbox,
  sendTestAlert,
  updateProblemReportStatus,
  type AnalyticsSummary,
  type ProblemReport,
  type ReportStatus,
} from '../lib/api'

export const Route = createFileRoute('/admin')({
  component: AdminPage,
})

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  return formatDateTime(value) || value
}

function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  if (seconds < 60) return `${seconds}s ago`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`
  return `${Math.floor(seconds / 86400)}d ago`
}

function reportVariant(status: ReportStatus) {
  if (status === 'resolved') return 'success' as const
  if (status === 'triaged') return 'info' as const
  if (status === 'ignored') return 'neutral' as const
  return 'warning' as const
}

export default function AdminPage() {
  const { userId } = useAuth()
  return userId ? <AccountAdminPage key={userId} userId={userId} /> : null
}

function AccountAdminPage({ userId }: { userId: string }) {
  const clerk = useClerk()
  const queryClient = useQueryClient()
  const getSessionToken = () => getAccountSessionToken(clerk, userId)
  const summaryKey = ['admin', userId, 'ops-summary'] as const
  const reportsKey = ['admin', userId, 'reports'] as const
  const eventsKey = ['admin', userId, 'ops-events'] as const
  const analyticsKey = ['admin', userId, 'analytics'] as const

  const summaryQuery = useQuery({
    queryKey: summaryKey,
    queryFn: async () => fetchOpsSummary(await getSessionToken()),
    retry: false,
    refetchInterval: 30_000,
  })
  const reportsQuery = useQuery({
    queryKey: reportsKey,
    queryFn: async () => fetchProblemReports(await getSessionToken()),
    enabled: summaryQuery.isSuccess,
    retry: false,
    refetchInterval: 60_000,
  })
  const eventsQuery = useQuery({
    queryKey: eventsKey,
    queryFn: async () => fetchOpsEvents(await getSessionToken(), 25),
    enabled: summaryQuery.isSuccess,
    retry: false,
    refetchInterval: 60_000,
  })
  const analyticsQuery = useQuery({
    queryKey: analyticsKey,
    queryFn: async () => fetchAnalyticsSummary(await getSessionToken(), 30),
    enabled: summaryQuery.isSuccess,
    retry: false,
    refetchInterval: 120_000,
  })

  const statusMutation = useMutation({
    mutationFn: async ({ id, status }: { id: string; status: ReportStatus }) =>
      updateProblemReportStatus(await getSessionToken(), id, status),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: reportsKey })
      void queryClient.invalidateQueries({ queryKey: summaryKey })
    },
  })

  const testAlertMutation = useMutation({
    mutationFn: async () => sendTestAlert(await getSessionToken()),
  })
  const outboxRetryMutation = useMutation({
    mutationFn: async () => retryOutbox(await getSessionToken(), true),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: summaryKey })
    },
  })

  const forbidden =
    summaryQuery.error instanceof Error &&
    summaryQuery.error.message.toLowerCase().includes('forbidden')

  if (forbidden) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-6 sm:px-8">
        <Alert variant="warning">
          <AlertTitle>Admin access required</AlertTitle>
          <AlertDescription>
            Your account is not listed in <code>ADMIN_USER_IDS</code>. Ask the owner to add your
            Clerk user id.
          </AlertDescription>
        </Alert>
      </div>
    )
  }

  const summary = summaryQuery.data
  const outbox = summary?.outbox
  const mcpAudit = summary?.mcp_audit
  const outboxCounts = outbox?.counts
  const reports = reportsQuery.data?.reports ?? []
  const events = eventsQuery.data?.events ?? []
  const analytics = analyticsQuery.data

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-4 px-5 py-6 sm:px-8">
        <PageHeader
          title="Operations"
          description="Live health and product analytics for the administrator. Not linked in navigation."
          actions={
            <>
              <Button
                size="sm"
                onClick={() => {
                  void summaryQuery.refetch()
                  if (summaryQuery.isSuccess) {
                    void reportsQuery.refetch()
                    void eventsQuery.refetch()
                    void analyticsQuery.refetch()
                  }
                }}
                loading={summaryQuery.isFetching || analyticsQuery.isFetching}
              >
                <RefreshCw />
                Refresh
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => testAlertMutation.mutate()}
                loading={testAlertMutation.isPending}
                disabled={!summaryQuery.isSuccess}
              >
                <Send />
                Test alert
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => outboxRetryMutation.mutate()}
                loading={outboxRetryMutation.isPending}
                disabled={!summaryQuery.isSuccess || summary?.database.ok === false}
              >
                <RotateCw />
                Retry outbox
              </Button>
            </>
          }
        />

        {summaryQuery.isError && !forbidden && (
          <Alert variant="destructive">
            <AlertTitle>Could not load operations summary</AlertTitle>
            <AlertDescription>
              {summaryQuery.error instanceof Error ? summaryQuery.error.message : 'Unknown error'}
            </AlertDescription>
          </Alert>
        )}

        {testAlertMutation.isSuccess && (
          <Alert variant={testAlertMutation.data.queued ? 'success' : 'warning'}>
            <AlertTitle>
              {testAlertMutation.data.queued ? 'Test alert queued' : 'Test alert not queued'}
            </AlertTitle>
            <AlertDescription>
              {testAlertMutation.data.queued
                ? `Check the admin inbox (${testAlertMutation.data.recipients} recipient${
                    testAlertMutation.data.recipients === 1 ? '' : 's'
                  }).`
                : 'Email is not configured. Set SES credentials and ADMIN_EMAILS.'}
            </AlertDescription>
          </Alert>
        )}

        {outboxRetryMutation.isSuccess && (
          <Alert variant="success">
            <AlertTitle>Outbox recovery requested</AlertTitle>
            <AlertDescription>
              {`Requeued ${outboxRetryMutation.data.requeued} failed email${
                outboxRetryMutation.data.requeued === 1 ? '' : 's'
              } and reclaimed ${outboxRetryMutation.data.reclaimed} stuck row${
                outboxRetryMutation.data.reclaimed === 1 ? '' : 's'
              }.`}
            </AlertDescription>
          </Alert>
        )}

        {(statusMutation.isError || testAlertMutation.isError || outboxRetryMutation.isError) && (
          <Alert variant="destructive">
            <AlertTitle>Admin action failed</AlertTitle>
            <AlertDescription>
              {(statusMutation.error || testAlertMutation.error || outboxRetryMutation.error)
                ?.message || 'Please retry.'}
            </AlertDescription>
          </Alert>
        )}

        {summary && (
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            <StatCard
              interactive={false}
              icon={Server}
              accent="brand"
              label="Environment"
              value={summary.environment}
              meta={summary.release || 'unknown release'}
              badge={
                <Badge variant={summary.database.ok ? 'success' : 'destructive'}>
                  {summary.database.ok ? 'DB healthy' : 'DB down'}
                </Badge>
              }
            />
            <StatCard
              interactive={false}
              icon={Bug}
              accent="notes"
              label="Server errors"
              value={summary.errors.last_24h}
              meta={`${summary.errors.last_hour} last hour`}
            />
            <StatCard
              interactive={false}
              icon={Activity}
              accent="tasks"
              label="Email worker"
              value={formatAge(summary.worker.age_seconds)}
              meta={`seen ${formatDate(summary.worker.last_seen_at)}`}
              badge={
                <Badge
                  variant={
                    summary.worker.age_seconds !== null &&
                    summary.worker.age_seconds <= summary.worker.stale_after_seconds
                      ? 'success'
                      : 'warning'
                  }
                >
                  {summary.worker.age_seconds === null ? 'missing' : 'heartbeat'}
                </Badge>
              }
            />
            <StatCard
              interactive={false}
              icon={Mail}
              accent="meals"
              label="Email outbox"
              value={outboxCounts?.pending ?? 0}
              meta={`${outboxCounts?.failed ?? 0} failed · oldest ${formatAge(
                outbox?.oldest_pending_age_seconds
              )}`}
            />
            <StatCard
              interactive={false}
              icon={Inbox}
              accent="vinyl"
              label="Problem reports"
              value={summary.problem_reports.open}
              meta={`${summary.problem_reports.last_24h} in last 24h`}
            />
            <StatCard
              interactive={false}
              icon={Send}
              accent="neutral"
              label="Admin email"
              value={summary.email.configured ? 'Configured' : 'Off'}
              meta={`${summary.email.recipients} recipient${
                summary.email.recipients === 1 ? '' : 's'
              }`}
            />
            {mcpAudit && (
              <StatCard
                interactive={false}
                icon={ShieldCheck}
                accent="neutral"
                label="Pending MCP revocation events"
                value={mcpAudit.pending_revocations}
                meta={
                  mcpAudit.pending_revocations > 0
                    ? `Oldest ${formatAge(mcpAudit.oldest_pending_age_seconds)}`
                    : undefined
                }
              />
            )}
          </div>
        )}

        <DetailCard>
          <DetailCardHeader
            icon={Bug}
            title="Top errors · 24h"
            subtitle="Grouped by route, exception type, and 10-minute bucket."
          />
          <div className="border-line border-t">
            {summary && (summary.errors.top_24h?.length ?? 0) > 0 ? (
              <div className="divide-line divide-y">
                {summary.errors.top_24h.map((item) => (
                  <div
                    key={item.fingerprint}
                    className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[13px]"
                  >
                    <div className="min-w-0">
                      <span className="text-ink font-medium">{item.error_type || 'Error'}</span>{' '}
                      <span className="text-ink-subtle">on {item.route || 'unknown route'}</span>
                    </div>
                    <div className="text-ink-subtle text-[11px]">
                      {item.count}× · last {formatDate(item.last_seen_at)}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-ink-subtle px-4 py-4 text-[13px]">
                {summary && !summary.database.ok
                  ? 'Database is unreachable; error data may be incomplete.'
                  : 'No server errors recorded. Good.'}
              </p>
            )}
          </div>
        </DetailCard>

        <AnalyticsSection
          data={analytics}
          isLoading={analyticsQuery.isLoading}
          isError={analyticsQuery.isError}
          error={analyticsQuery.error}
          onRetry={() => void analyticsQuery.refetch()}
        />

        <DetailCard>
          <DetailCardHeader
            icon={Inbox}
            title="Problem reports"
            subtitle="Persisted before email, so they survive a broken mail path."
          />
          <div className="border-line space-y-2 border-t p-3">
            {reportsQuery.isLoading ? (
              <p className="text-ink-subtle px-1 py-2 text-[13px]">Loading reports…</p>
            ) : reportsQuery.isError ? (
              <p className="text-destructive px-1 py-2 text-[13px]">Could not load reports.</p>
            ) : reports.length === 0 ? (
              <p className="text-ink-subtle px-1 py-2 text-[13px]">No reports.</p>
            ) : (
              reports.map((report) => (
                <ReportRow
                  key={report.id}
                  report={report}
                  onStatus={(status) => statusMutation.mutate({ id: report.id, status })}
                  busy={statusMutation.isPending}
                />
              ))
            )}
          </div>
        </DetailCard>

        <DetailCard>
          <DetailCardHeader
            icon={Activity}
            title="Recent ops events"
            subtitle="Newest 25 errors and degraded-dependency events."
          />
          <div className="border-line border-t px-4 pb-3">
            <Disclosure
              summary="Show events"
              hint={`${events.length} events`}
              className="border-0 pt-3"
            >
              {eventsQuery.isError ? (
                <p className="text-destructive text-[13px]">Could not load ops events.</p>
              ) : events.length === 0 ? (
                <p className="text-ink-subtle text-[13px]">No events recorded.</p>
              ) : (
                <div className="divide-line divide-y">
                  {events.map((event) => (
                    <div key={event.id} className="py-2.5 text-[13px]">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-ink font-medium">
                          {event.status} {event.error_type || 'Error'}
                        </span>
                        <span className="text-ink-subtle text-[11px]">
                          {formatDate(event.created_at)}
                        </span>
                      </div>
                      <p className="text-ink-muted">
                        {event.method} {event.route || event.path || '—'}
                      </p>
                      {event.message && (
                        <p className="text-ink-subtle mt-1 line-clamp-2 text-[11px]">
                          {event.message}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Disclosure>
          </div>
        </DetailCard>
      </div>
    </div>
  )
}

function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value > 0 && value < 0.01) return '<1%'
  return `${Math.round(value * 100)}%`
}

function formatCohortWeek(value: string): string {
  const parsed = new Date(`${value}T00:00:00`)
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function AnalyticsSection({
  data,
  isLoading,
  isError,
  error,
  onRetry,
}: {
  data: AnalyticsSummary | undefined
  isLoading: boolean
  isError: boolean
  error: unknown
  onRetry: () => void
}) {
  const maxDaily =
    data && Array.isArray(data.daily) ? Math.max(1, ...data.daily.map((day) => day.count)) : 1
  // Rolling deploys can serve this bundle against an older backend response.
  const schemaReady =
    !!data &&
    Array.isArray(data.daily) &&
    Array.isArray(data.by_name) &&
    !!data.activation &&
    !!data.north_star &&
    !!data.breadth &&
    !!data.trust &&
    Array.isArray(data.cohorts)

  return (
    <DetailCard>
      <DetailCardHeader
        icon={BarChart3}
        title={`Product analytics · ${data?.days ?? 30}d`}
        subtitle={
          data
            ? `Aggregates only · generated ${formatDateTime(data.generated_at)}`
            : 'Aggregates only — activation, the recall loop, domain breadth, and weekly retention.'
        }
      />

      {isLoading ? (
        <p className="text-ink-subtle border-line border-t px-4 py-4 text-[13px]">
          Loading analytics…
        </p>
      ) : isError || !data ? (
        <div className="border-line flex flex-wrap items-center justify-between gap-2 border-t px-4 py-4">
          <p className="text-destructive text-[13px]">
            {error instanceof Error ? error.message : 'Could not load analytics.'}
          </p>
          <Button size="sm" variant="outline" onClick={onRetry}>
            Retry
          </Button>
        </div>
      ) : !schemaReady ? (
        <p className="text-ink-subtle border-line border-t px-4 py-4 text-[13px]">
          This page is newer than the API response. Deploy the backend, then refresh.
        </p>
      ) : (
        <>
          <div className="border-line grid grid-cols-1 gap-2.5 border-t p-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              interactive={false}
              metaWrap
              icon={TrendingUp}
              accent="brand"
              label="Answers / active user"
              value={
                data.north_star.active_users === 0
                  ? '—'
                  : data.north_star.per_active_user.toFixed(2)
              }
              meta={`${data.north_star.answered_questions} answers / ${
                data.north_star.active_users
              } active · ${data.north_star.window_days}d`}
            />
            <StatCard
              interactive={false}
              metaWrap
              icon={Activity}
              accent="tasks"
              label={`Activation (${data.activation.window_days}-day)`}
              value={data.activation.mature_users === 0 ? '—' : formatPercent(data.activation.rate)}
              meta={`${data.activation.activated_users} of ${
                data.activation.mature_users
              } matured · ${data.activation.new_users} new`}
            />
            <StatCard
              interactive={false}
              metaWrap
              icon={Users}
              accent="vinyl"
              label="2+ domains"
              value={data.breadth.active_users === 0 ? '—' : formatPercent(data.breadth.rate)}
              meta={`${data.breadth.multi_domain_users} of ${data.breadth.active_users} active users`}
            />
            <StatCard
              interactive={false}
              metaWrap
              icon={FileText}
              accent="meals"
              label="Sources opened"
              value={data.trust.answers === 0 ? '—' : formatPercent(data.trust.rate)}
              meta={`${data.trust.citation_opens} citation opens / ${data.trust.answers} answers`}
            />
          </div>

          <p className="text-ink-subtle px-4 pb-2 text-[11px]">
            Activation only counts users whose 7-day window has matured; a first event is the signup
            proxy.
          </p>

          <div className="border-line border-t px-4 pt-3 pb-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="text-ink text-[13px] font-semibold">Daily events</h4>
              <span className="text-ink-subtle text-[11px]">
                {data.total_events} events · {data.unique_users} users
              </span>
            </div>
            <div className="mt-2 flex h-10 items-end gap-[2px]" aria-hidden>
              {data.daily.map((day) => (
                <div
                  key={day.date}
                  className="bg-brand/50 flex-1 rounded-sm"
                  style={{
                    height: day.count === 0 ? '0' : `${Math.max(4, (day.count / maxDaily) * 100)}%`,
                  }}
                  title={`${day.date}: ${day.count}`}
                />
              ))}
            </div>
            <div className="sr-only">
              <table>
                <caption>Daily events</caption>
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Events</th>
                  </tr>
                </thead>
                <tbody>
                  {data.daily.map((day) => (
                    <tr key={day.date}>
                      <td>{day.date}</td>
                      <td>{day.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="border-line border-t px-4 py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="text-ink text-[13px] font-semibold">Weekly retention</h4>
              <span className="text-ink-subtle text-[11px]">Last 8 cohort weeks</span>
            </div>
            {data.cohorts.length === 0 ? (
              <p className="text-ink-subtle mt-1 text-[12px]">
                No new-user cohorts in this window yet.
              </p>
            ) : (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-[12px]">
                  <caption className="sr-only">Weekly new-user retention</caption>
                  <thead>
                    <tr className="text-ink-subtle">
                      <th scope="col" className="py-1 pr-3 font-medium">
                        Cohort
                      </th>
                      <th scope="col" className="px-2 py-1 font-medium">
                        Users
                      </th>
                      <th scope="col" className="px-2 py-1 font-medium">
                        W1
                      </th>
                      <th scope="col" className="px-2 py-1 font-medium">
                        W2
                      </th>
                      <th scope="col" className="px-2 py-1 font-medium">
                        W3
                      </th>
                      <th scope="col" className="px-2 py-1 font-medium">
                        W4
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-line divide-y">
                    {data.cohorts.map((cohort) => (
                      <tr key={cohort.week_start}>
                        <td className="text-ink py-1.5 pr-3">
                          {formatCohortWeek(cohort.week_start)}
                        </td>
                        <td className="text-ink-muted px-2 py-1.5">{cohort.cohort_size}</td>
                        {[cohort.w1, cohort.w2, cohort.w3, cohort.w4].map((rate, index) => (
                          <td key={index} className="text-ink-muted px-2 py-1.5">
                            {formatPercent(rate)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-ink-subtle mt-2 text-[11px]">
              W1–W4 = active in the Nth week after signup. — means the window has not elapsed yet.
              Rates on cohorts under 5 users are noisy.
            </p>
          </div>

          <div className="border-line border-t px-4 py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="text-ink text-[13px] font-semibold">Events</h4>
              <span className="text-ink-subtle text-[11px]">
                Top {Math.min(10, data.by_name.length)} of {data.by_name.length}
              </span>
            </div>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
              {data.by_name.slice(0, 10).map((item) => (
                <span key={item.name} className="text-ink-muted text-[12px]">
                  <span className="text-ink font-medium">{item.count}</span> {item.name}
                </span>
              ))}
              {data.by_name.length === 0 && (
                <span className="text-ink-subtle text-[12px]">No events yet.</span>
              )}
            </div>
          </div>
        </>
      )}
    </DetailCard>
  )
}

function ReportRow({
  report,
  onStatus,
  busy,
}: {
  report: ProblemReport
  onStatus: (status: ReportStatus) => void
  busy: boolean
}) {
  return (
    <div className="border-line bg-surface-muted/40 rounded-lg border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Badge variant={reportVariant(report.status)}>{report.status}</Badge>
          <span className="text-ink text-[13px] font-medium">{formatDate(report.created_at)}</span>
        </div>
        <span className="text-ink-subtle text-[11px]">{report.page || 'unknown page'}</span>
      </div>
      <p className="text-ink mt-2 text-[13px] whitespace-pre-wrap">
        {report.message || '(no message)'}
      </p>
      <p className="text-ink-subtle mt-1 text-[11px]">
        User: {report.user_id || 'anonymous'} · Notified: {formatDate(report.notified_at)}
      </p>
      {report.status !== 'resolved' && report.status !== 'ignored' && (
        <div className="mt-2 flex gap-2">
          {report.status === 'new' && (
            <Button size="xs" variant="outline" disabled={busy} onClick={() => onStatus('triaged')}>
              Mark triaged
            </Button>
          )}
          <Button size="xs" variant="outline" disabled={busy} onClick={() => onStatus('resolved')}>
            Mark resolved
          </Button>
          <Button size="xs" variant="ghost" disabled={busy} onClick={() => onStatus('ignored')}>
            Ignore
          </Button>
        </div>
      )}
    </div>
  )
}
