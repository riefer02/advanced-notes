import { useState } from 'react'
import { useClerk } from '@clerk/react'
import { Link } from '@tanstack/react-router'
import {
  CheckCircle2,
  ChevronRight,
  Download,
  FileArchive,
  FileJson,
  Gauge,
  MessageCircle,
  Trash2,
  Users,
} from 'lucide-react'

import { DeleteAccountDialog } from '../DeleteAccountDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader } from '@/components/ui/detail'
import { useUsage } from '../../hooks/useUsage'
import { track } from '../../lib/analytics'
import { fetchAccountExport, type ExportFormat } from '../../lib/api'
import { formatUtcDate } from '../../lib/format'
import { cn } from '@/lib/utils'

export function AccountSettings() {
  return (
    <div className="space-y-4">
      <UsageCard />
      <MoreCard />
      <ExportCard />
      <DeleteAccountCard />
    </div>
  )
}

function MoreCard() {
  const links = [
    {
      to: '/friends' as const,
      label: 'Shared spaces',
      description: 'People you share notes and meals with.',
      icon: Users,
    },
    {
      to: '/todos' as const,
      label: 'Open loops',
      description: 'Tasks and follow-ups from your notes.',
      icon: CheckCircle2,
    },
    {
      to: '/feedback' as const,
      label: 'Feedback',
      description: 'Tell the person running Chisos what to fix.',
      icon: MessageCircle,
    },
  ]

  return (
    <DetailCard>
      <DetailCardHeader title="More" subtitle="The quieter parts of the app." />
      <div className="border-line divide-line divide-y border-t">
        {links.map((link) => (
          <Link
            key={link.to}
            to={link.to}
            className="hover:bg-surface-muted focus-visible:ring-ring flex items-center justify-between gap-3 px-4 py-3 transition-colors focus-visible:ring-2 focus-visible:outline-none"
          >
            <span className="flex min-w-0 items-center gap-3">
              <link.icon className="text-ink-subtle size-4 shrink-0" aria-hidden />
              <span className="min-w-0">
                <span className="text-ink block text-13 font-medium">{link.label}</span>
                <span className="text-ink-subtle block text-xs">{link.description}</span>
              </span>
            </span>
            <ChevronRight className="text-ink-subtle size-4 shrink-0" aria-hidden />
          </Link>
        ))}
      </div>
    </DetailCard>
  )
}

function formatUsageAmount(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function UsageCard() {
  const { data, isLoading, error, refresh } = useUsage()

  return (
    <DetailCard>
      <DetailCardHeader
        icon={Gauge}
        title="Usage"
        subtitle="Transcription minutes and AI calls this month."
      />
      <div className="border-line space-y-4 border-t px-4 py-4">
        {isLoading ? (
          <div className="text-ink-subtle text-13">Loading usage…</div>
        ) : error ? (
          <div className="flex items-center justify-between gap-3">
            <p className="text-destructive text-13">Could not load usage.</p>
            <Button variant="ghost" size="xs" onClick={() => void refresh()}>
              Try again
            </Button>
          </div>
        ) : data ? (
          <>
            <UsageBar
              label="Transcription"
              used={data.transcription_minutes_used}
              limit={data.transcription_minutes_limit}
              unit="minutes"
            />
            <UsageBar
              label="AI calls"
              used={data.ai_calls_used}
              limit={data.ai_calls_limit}
              unit="calls"
            />
            <div className="text-ink-subtle flex flex-wrap items-center gap-2 text-xs">
              <span>Resets {formatUtcDate(data.period_end)}</span>
              <span aria-hidden>·</span>
              <Badge variant="neutral" className="capitalize">
                {data.tier}
              </Badge>
            </div>
          </>
        ) : null}
      </div>
    </DetailCard>
  )
}

function UsageBar({
  label,
  used,
  limit,
  unit,
}: {
  label: string
  used: number
  limit: number
  unit: string
}) {
  const percent = limit > 0 ? Math.min(100, (used / limit) * 100) : 0
  const nearLimit = percent >= 80

  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-ink text-13 font-medium">{label}</span>
        <span className={cn('text-xs tabular-nums', nearLimit ? 'text-warning' : 'text-ink-muted')}>
          {formatUsageAmount(used)} / {formatUsageAmount(limit)} {unit}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={used}
        className="bg-surface-muted h-1.5 overflow-hidden rounded-full"
      >
        <div
          className={cn('h-full rounded-full', nearLimit ? 'bg-warning' : 'bg-brand')}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  )
}

function ExportCard() {
  const [exporting, setExporting] = useState<ExportFormat | null>(null)
  const [exported, setExported] = useState<ExportFormat | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)

  const handleExport = async (format: ExportFormat) => {
    track('data_export_started', { format })
    setExporting(format)
    setExported(null)
    setExportError(null)
    try {
      const { blob, filename } = await fetchAccountExport(format)
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      const stamp = new Date().toISOString().slice(0, 10)
      anchor.download = filename ?? `chisos-export-${stamp}.${format}`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setExported(format)
    } catch (error) {
      setExportError(error instanceof Error ? error.message : 'Could not build your export.')
    } finally {
      setExporting(null)
    }
  }

  return (
    <DetailCard>
      <DetailCardHeader
        icon={Download}
        title="Export data"
        subtitle="Take a portable copy with you."
      />
      <div className="border-line space-y-3 border-t px-4 py-4">
        <p className="text-ink-muted text-13 leading-5">
          Notes and library data as Markdown with JSON. Audio files are not included.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            onClick={() => void handleExport('zip')}
            loading={exporting === 'zip'}
            disabled={!!exporting}
          >
            <FileArchive />
            Download .zip
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleExport('json')}
            loading={exporting === 'json'}
            disabled={!!exporting}
          >
            <FileJson />
            JSON only
          </Button>
        </div>
        {exported && (
          <p className="text-positive text-xs" role="status">
            Download started ({exported === 'zip' ? 'JSON + Markdown' : 'JSON'}).
          </p>
        )}
        {exportError && (
          <p className="text-destructive text-xs" role="status">
            {exportError}
          </p>
        )}
      </div>
    </DetailCard>
  )
}

function DeleteAccountCard() {
  const { signOut } = useClerk()
  const [deleteOpen, setDeleteOpen] = useState(false)

  return (
    <>
      <DetailCard className="border-destructive/20">
        <DetailCardHeader
          icon={Trash2}
          title="Delete account"
          subtitle="Permanently remove your data. This cannot be undone."
        />
        <div className="border-line flex flex-wrap items-center justify-between gap-3 border-t px-4 py-4">
          <p className="text-ink-muted max-w-xl text-13 leading-5">
            Deletes notes, audio, todos, meals, vinyl records, shares, profile, and usage history.
          </p>
          <Button
            variant="destructive"
            size="sm"
            onClick={() => {
              track('account_deletion_started')
              setDeleteOpen(true)
            }}
          >
            Delete account
          </Button>
        </div>
      </DetailCard>

      <DeleteAccountDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onDeleted={() => {
          void signOut({ redirectUrl: '/' }).catch(() => window.location.assign('/'))
        }}
      />
    </>
  )
}
