import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ChevronDown, History } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { DetailCard } from '@/components/ui/detail'
import {
  fetchMcpActivity,
  mcpActivityKey,
  type McpAuditEvent,
  type PersonalToken,
} from '@/lib/api/mcpTokens'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

const ACTION_LABELS: Record<McpAuditEvent['action'], string> = {
  issue_token: 'Token created',
  revoke_token: 'Token revoked',
  create: 'Created a note',
  update: 'Edited a note',
  delete: 'Moved a note to Trash',
  restore: 'Restored a note',
}

const OUTCOME_LABELS: Partial<Record<McpAuditEvent['outcome'], string>> = {
  changed: 'Changed',
  unchanged: 'No changes',
  replayed: 'Duplicate',
}

interface McpActivityCardProps {
  userId: string
  getSessionToken: () => Promise<string>
  tokens: PersonalToken[] | undefined
}

/**
 * Audit history stays collapsed by default: it is useful when something looks
 * wrong, but it is not part of everyday settings.
 */
export function McpActivityCard({ userId, getSessionToken, tokens }: McpActivityCardProps) {
  const [open, setOpen] = useState(false)
  const [cursor, setCursor] = useState<string>()
  const activity = useQuery({
    queryKey: [...mcpActivityKey(userId), cursor],
    queryFn: async () => fetchMcpActivity(await getSessionToken(), cursor),
    enabled: open,
    gcTime: 0,
    retry: false,
  })
  const events = activity.data?.events ?? []
  const nextCursor = activity.data?.next_cursor
  const tokenLabels = new Map(tokens?.map((token) => [token.id, token.label]))

  return (
    <DetailCard>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls="mcp-activity"
        className="hover:bg-surface-muted/60 focus-visible:ring-ring flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="bg-surface-muted text-ink-muted grid size-7 shrink-0 place-items-center rounded-md">
          <History className="size-3.5" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="text-ink block text-[13px] leading-5 font-semibold tracking-[-0.01em]">
            Activity
          </span>
          <span className="text-ink-subtle mt-0.5 block text-xs leading-4">
            Token changes and note edits from the last 30 days.
          </span>
        </span>
        <ChevronDown
          className={cn(
            'text-ink-subtle size-4 shrink-0 transition-transform',
            !open && '-rotate-90'
          )}
          aria-hidden
        />
      </button>

      {open && (
        <div
          id="mcp-activity"
          className="border-line space-y-3 border-t px-4 py-4"
          aria-busy={activity.isFetching}
        >
          {activity.isError && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-destructive text-[13px]" role="alert">
                Could not load activity.
              </p>
              <Button variant="ghost" size="xs" onClick={() => void activity.refetch()}>
                Try again
              </Button>
            </div>
          )}
          {activity.isPending && (
            <p className="text-ink-subtle text-[13px]" role="status">
              Loading activity…
            </p>
          )}
          {activity.isSuccess && !events.length && (
            <p className="text-ink-muted text-[13px]">No activity in this period.</p>
          )}
          {!!events.length && (
            <ol className="divide-line divide-y">
              {events.map((event) => (
                <li
                  key={event.id}
                  className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2"
                >
                  <div className="min-w-0">
                    <p className="text-ink text-[13px] font-medium">
                      {ACTION_LABELS[event.action]}
                      {OUTCOME_LABELS[event.outcome] && (
                        <span className="text-ink-subtle font-normal">
                          {' '}
                          · {OUTCOME_LABELS[event.outcome]}
                        </span>
                      )}
                    </p>
                    <p className="text-ink-subtle text-xs">
                      {event.credential_type === 'oauth'
                        ? 'Connected client'
                        : (tokenLabels.get(event.credential_id ?? '') ?? 'Personal access token')}
                      {event.note_id && (
                        <>
                          {' · '}
                          <Link
                            to="/notes"
                            search={{ note: event.note_id }}
                            className="hover:text-ink underline underline-offset-2"
                          >
                            Open note
                          </Link>
                        </>
                      )}
                    </p>
                  </div>
                  <time
                    className="text-ink-subtle text-xs tabular-nums"
                    dateTime={event.occurred_at}
                  >
                    {formatDateTime(event.occurred_at)}
                  </time>
                </li>
              ))}
            </ol>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="ghost"
              size="xs"
              disabled={activity.isFetching}
              onClick={() => (cursor ? setCursor(undefined) : void activity.refetch())}
            >
              {cursor ? 'Latest activity' : 'Refresh activity'}
            </Button>
            {nextCursor && (
              <Button
                variant="outline"
                size="xs"
                disabled={activity.isFetching}
                onClick={() => setCursor(nextCursor)}
              >
                Older activity
              </Button>
            )}
          </div>
        </div>
      )}
    </DetailCard>
  )
}
