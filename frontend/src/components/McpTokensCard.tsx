import { useState, type FormEvent, type ReactNode } from 'react'
import { useAuth, useClerk, useReverification } from '@clerk/react'
import { isReverificationCancelledError } from '@clerk/react/errors'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader, Disclosure } from '@/components/ui/detail'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { getAccountSessionToken } from '@/lib/account-session'
import {
  fetchMcpTokens,
  issueMcpToken,
  mcpActivityKey,
  NOTE_PERMISSION_LABELS,
  NOTE_PERMISSIONS,
  revokeMcpToken,
  type IssueTokenInput,
  type NoteScope,
  type TokenLifetime,
} from '@/lib/api/mcpTokens'
import { formatUtcDate } from '@/lib/format'
import { McpActivityCard } from './McpActivityCard'

export function McpTokensCard() {
  const { userId } = useAuth()
  return userId ? <AccountMcpSettings key={userId} userId={userId} /> : null
}

function AccountMcpSettings({ userId }: { userId: string }) {
  const clerk = useClerk()
  const client = useQueryClient()
  const queryKey = ['mcp-personal-tokens', userId]
  const { data, isPending, isError } = useQuery({
    queryKey,
    queryFn: async () => fetchMcpTokens(await getSessionToken()),
  })

  function getSessionToken(skipCache = false) {
    return getAccountSessionToken(clerk, userId, skipCache)
  }

  function refresh() {
    return Promise.all([
      client.invalidateQueries({ queryKey }),
      client.invalidateQueries({ queryKey: mcpActivityKey(userId) }),
    ])
  }

  if (isPending) {
    return (
      <TokensCardShell>
        <p className="text-ink-subtle text-[13px]">Loading personal access tokens…</p>
      </TokensCardShell>
    )
  }

  if (isError) {
    return (
      <TokensCardShell>
        <p className="text-destructive text-[13px]">Could not load personal access tokens.</p>
        <Button
          variant="outline"
          size="sm"
          className="mt-3"
          onClick={() => void client.invalidateQueries({ queryKey })}
        >
          Try again
        </Button>
      </TokensCardShell>
    )
  }

  if (!data.can_create && !data.tokens.length) {
    return (
      <TokensCardShell>
        <p className="text-ink-muted text-[13px] leading-5">
          Personal access tokens are available to enrolled accounts only.
        </p>
      </TokensCardShell>
    )
  }

  return (
    <div className="space-y-4">
      <AccountTokens
        userId={userId}
        data={data}
        getSessionToken={getSessionToken}
        refresh={refresh}
      />
      <McpActivityCard userId={userId} getSessionToken={getSessionToken} tokens={data.tokens} />
    </div>
  )
}

function TokensCardShell({ children }: { children: ReactNode }) {
  return (
    <DetailCard>
      <DetailCardHeader
        icon={KeyRound}
        title="Personal access tokens"
        subtitle="Connect scripts and tools to your notes."
      />
      <div className="border-line border-t px-4 py-4">{children}</div>
    </DetailCard>
  )
}

interface AccountTokensProps {
  userId: string
  data: Awaited<ReturnType<typeof fetchMcpTokens>>
  getSessionToken: (skipCache?: boolean) => Promise<string>
  refresh: () => Promise<unknown>
}

function AccountTokens({ userId, data, getSessionToken, refresh }: AccountTokensProps) {
  const clerk = useClerk()
  const [formOpen, setFormOpen] = useState(false)
  const [label, setLabel] = useState('')
  const [scopes, setScopes] = useState<NoteScope[]>(['notes:read'])
  const [lifetime, setLifetime] = useState<TokenLifetime>(30)
  const [secret, setSecret] = useState('')
  const [copied, setCopied] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const issue = useReverification(async (input: IssueTokenInput) =>
    issueMcpToken(input, await getSessionToken(true))
  )

  async function handleIssue(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await issue({ label, scopes, expires_in_days: lifetime })
      if (!('secret' in result)) throw new Error('Recent verification is required.')
      if (clerk.session?.user.id === userId) {
        setSecret(result.secret)
        setCopied(false)
        setLabel('')
        setScopes(['notes:read'])
        setLifetime(30)
        setFormOpen(false)
      }
      await refresh()
    } catch (failure) {
      if (!isReverificationCancelledError(failure)) {
        setError(failure instanceof Error ? failure.message : 'Could not create the token.')
      }
    } finally {
      setBusy(false)
    }
  }

  async function handleRevoke(id: string) {
    setError('')
    setBusy(true)
    try {
      await revokeMcpToken(id, await getSessionToken())
      await refresh()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not revoke the token.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <DetailCard>
      <DetailCardHeader
        icon={KeyRound}
        title="Personal access tokens"
        subtitle="Connect scripts and tools to your notes."
        action={
          data.can_create && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setError('')
                setFormOpen(true)
              }}
            >
              Create token
            </Button>
          )
        }
      />
      <div className="border-line space-y-3 border-t px-4 py-4">
        {error && !formOpen && !secret && (
          <p role="alert" className="text-destructive text-[13px]">
            {error}
          </p>
        )}

        {data.tokens.length === 0 ? (
          <p className="text-ink-muted text-[13px]">No tokens yet.</p>
        ) : (
          data.tokens.map((token) => {
            const expired = Date.parse(token.expires_at) <= Date.now()
            return (
              <div
                key={token.id}
                className="border-line flex flex-wrap items-center justify-between gap-2 border-b pb-3 last:border-b-0 last:pb-0"
              >
                <div className="min-w-0">
                  <p className="text-ink text-[13px] font-medium">
                    {token.label}{' '}
                    <code className="text-ink-subtle text-xs font-normal">{token.hint}</code>
                  </p>
                  <p className="text-ink-subtle text-xs">
                    {token.revoked_at
                      ? 'Revoked'
                      : expired
                        ? 'Expired'
                        : 'Expires ' + formatUtcDate(token.expires_at)}
                    {token.last_used_at && ' · Last used ' + formatUtcDate(token.last_used_at)}
                  </p>
                  <p className="text-ink-subtle text-xs">
                    {token.scopes.map((scope) => NOTE_PERMISSION_LABELS[scope]).join(', ')}
                  </p>
                </div>
                {!token.revoked_at && !expired && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    onClick={() => void handleRevoke(token.id)}
                  >
                    Revoke<span className="sr-only"> {token.label}</span>
                  </Button>
                )}
              </div>
            )
          })
        )}

        {data.resource && (
          <Disclosure summary="Connection URL" hint="For client setup">
            <code className="text-ink-muted block text-xs break-all">{data.resource}</code>
          </Disclosure>
        )}
      </div>

      <Dialog
        open={formOpen}
        onOpenChange={(open) => {
          if (!busy) setFormOpen(open)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create a personal access token</DialogTitle>
            <DialogDescription>Choose which note actions this token can perform.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleIssue} className="grid gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor="mcp-token-label">Label</Label>
              <Input
                id="mcp-token-label"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                maxLength={80}
                required
              />
            </div>
            <fieldset className="grid gap-2 text-sm">
              <legend className="mb-2 font-medium">Permissions</legend>
              {(Object.keys(NOTE_PERMISSIONS) as NoteScope[]).map((scope) => (
                <label key={scope} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={scopes.includes(scope)}
                    onChange={(e) =>
                      setScopes(
                        e.target.checked
                          ? [...scopes, scope]
                          : scopes.filter((value) => value !== scope)
                      )
                    }
                  />
                  {NOTE_PERMISSIONS[scope]}
                </label>
              ))}
            </fieldset>
            <div className="grid gap-1.5">
              <Label htmlFor="mcp-token-expiry">Expires in</Label>
              <select
                id="mcp-token-expiry"
                className="border-line bg-background rounded-md border p-2 text-sm"
                value={lifetime}
                onChange={(e) => setLifetime(Number(e.target.value) as TokenLifetime)}
              >
                {[7, 30, 90].map((days) => (
                  <option key={days} value={days}>
                    {days} days
                  </option>
                ))}
              </select>
            </div>
            {error && (
              <p role="alert" className="text-destructive text-sm">
                {error}
              </p>
            )}
            <Button type="submit" loading={busy} disabled={!label.trim() || scopes.length === 0}>
              Create token
            </Button>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(secret)}
        onOpenChange={(open) => {
          if (!open) {
            setSecret('')
            setCopied(false)
            setError('')
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Copy your token</DialogTitle>
            <DialogDescription>
              Save it securely. This is the only time you’ll see it.
            </DialogDescription>
          </DialogHeader>
          <Input readOnly aria-label="Personal access token" value={secret} className="font-mono" />
          <Button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(secret)
                setCopied(true)
              } catch {
                setError('Clipboard unavailable. Select and copy the token manually.')
              }
            }}
          >
            {copied ? 'Copied' : 'Copy token'}
          </Button>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
        </DialogContent>
      </Dialog>
    </DetailCard>
  )
}
