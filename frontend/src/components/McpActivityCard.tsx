import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { History } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader } from '@/components/ui/detail'
import {
  fetchMcpActivity,
  mcpActivityKey,
  type McpAuditEvent,
  type PersonalToken,
} from '@/lib/api/mcpTokens'
import { formatDateTime } from '@/lib/format'

const ACTION_LABELS: Record<McpAuditEvent['action'], string> = {
  issue_token: 'Token created',
  revoke_token: 'Token revoked',
  create: 'Create note',
  update: 'Edit note',
  delete: 'Move note to Trash',
  restore: 'Restore note',
}

const OUTCOME_LABELS: Partial<Record<McpAuditEvent['outcome'], string>> = {
  changed: 'Changed',
  unchanged: 'No changes',
  replayed: 'Replayed',
}

interface McpActivityCardProps {
  userId: string
  getSessionToken: () => Promise<string>
  tokens: PersonalToken[] | undefined
  showWhenEmpty: boolean
}

export function McpActivityCard({
  userId,
  getSessionToken,
  tokens,
  showWhenEmpty,
}: McpActivityCardProps) {
  const [cursor, setCursor] = useState<string>()
  const activity = useQuery({
    queryKey: [...mcpActivityKey(userId), cursor],
    queryFn: async () => fetchMcpActivity(await getSessionToken(), cursor),
    gcTime: 0,
    retry: false,
  })
  const events = activity.data?.events ?? []
  const nextCursor = activity.data?.next_cursor
  if (!showWhenEmpty && !cursor && !events.length) return null

  const tokenLabels = new Map(tokens?.map((token) => [token.id, token.label]))
  const visibleEventIds = new Set(events.map((event) => event.id))

  return (
    <DetailCard>
      <DetailCardHeader
        icon={History}
        title="MCP activity"
        subtitle="Token changes and note writes from the last 30 days."
      />
      <div className="border-line space-y-3 border-t px-4 py-4" aria-busy={activity.isFetching}>
        {activity.isError && (
          <p className="text-destructive text-sm" role="alert">
            Could not load MCP activity.
          </p>
        )}
        {activity.isPending && (
          <p className="text-ink-subtle text-sm" role="status">
            Loading activity…
          </p>
        )}
        {activity.isSuccess && !events.length && (
          <p className="text-ink-subtle text-sm">No activity in this period.</p>
        )}
        {!!events.length && (
          <ol className="divide-line divide-y">
            {events.map((event) => (
              <li
                id={`mcp-event-${event.id}`}
                key={event.id}
                className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium">
                    {ACTION_LABELS[event.action]}
                    {OUTCOME_LABELS[event.outcome] && (
                      <span className="text-ink-subtle font-normal">
                        {' '}
                        · {OUTCOME_LABELS[event.outcome]}
                      </span>
                    )}
                  </p>
                  <p className="text-ink-subtle break-words text-xs">
                    {event.credential_type === 'oauth'
                      ? 'Connected client'
                      : (tokenLabels.get(event.credential_id ?? '') ?? 'Personal access token')}
                  </p>
                  {(event.note_id ||
                    (event.original_event_id && visibleEventIds.has(event.original_event_id))) && (
                    <div className="flex flex-wrap gap-3 text-xs">
                      {event.note_id && (
                        <Link
                          to="/notes"
                          search={{ note: event.note_id }}
                          className="underline underline-offset-2"
                        >
                          Open note
                        </Link>
                      )}
                      {event.original_event_id && visibleEventIds.has(event.original_event_id) && (
                        <a
                          href={`#mcp-event-${event.original_event_id}`}
                          className="underline underline-offset-2"
                        >
                          Original activity
                        </a>
                      )}
                    </div>
                  )}
                </div>
                <time className="text-ink-subtle text-xs tabular-nums" dateTime={event.occurred_at}>
                  {formatDateTime(event.occurred_at)}
                </time>
              </li>
            ))}
          </ol>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={activity.isFetching}
            onClick={() => (cursor ? setCursor(undefined) : void activity.refetch())}
          >
            {cursor ? 'Latest activity' : 'Refresh activity'}
          </Button>
          {nextCursor && (
            <Button
              variant="ghost"
              size="sm"
              disabled={activity.isFetching}
              onClick={() => setCursor(nextCursor)}
            >
              Older activity
            </Button>
          )}
        </div>
      </div>
    </DetailCard>
  )
}
