import { useEffect, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useAuth } from '@clerk/clerk-react'
import { ArrowRight, ListChecks, Sparkles, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader } from '@/components/ui/detail'
import { useAppShell } from './layout/AppShell'

const DISMISS_KEY = 'chisos:first-run-dismissed'
const QUESTION_PROMPT_KEY = 'chisos:first-question-prompt-dismissed'
const HAS_ASKED_KEY = 'chisos:has-asked'

function scopedKey(base: string, userId: string | null | undefined): string {
  return `${base}:${userId ?? 'anonymous'}`
}

function readFlag(key: string): boolean {
  if (typeof window === 'undefined') return false
  try {
    return window.localStorage.getItem(key) === '1'
  } catch {
    return false
  }
}

function writeFlag(key: string): void {
  try {
    window.localStorage.setItem(key, '1')
  } catch {
    // Private browsing can block storage; the state still holds for this visit.
  }
}

const ROW_CLASS =
  'group hover:bg-surface-muted/60 focus-visible:bg-surface-muted/60 flex w-full items-center justify-between gap-4 px-4 py-2.5 text-left transition-colors focus-visible:outline-none'

function RowContent({ label, why }: { label: string; why: string }) {
  return (
    <>
      <span className="min-w-0">
        <span className="text-ink block text-[13px] leading-5 font-medium">{label}</span>
        <span className="text-ink-subtle block text-xs leading-4">{why}</span>
      </span>
      <ArrowRight className="text-ink-subtle size-3.5 shrink-0 opacity-60" aria-hidden />
    </>
  )
}

/**
 * First-run guidance that replaces an empty Today view.
 *
 * Dismissal is per user so a second account on a shared browser still sees it.
 */
export function FirstRunChecklist() {
  const { userId } = useAuth()
  const { openAsk } = useAppShell()
  const [dismissed, setDismissed] = useState(() => readFlag(scopedKey(DISMISS_KEY, userId)))

  useEffect(() => {
    setDismissed(readFlag(scopedKey(DISMISS_KEY, userId)))
  }, [userId])

  if (dismissed) return null

  const handleDismiss = () => {
    writeFlag(scopedKey(DISMISS_KEY, userId))
    setDismissed(true)
  }

  return (
    <DetailCard>
      <DetailCardHeader
        title="Start with one capture"
        subtitle="Three steps. The third is the one that matters."
        icon={ListChecks}
        action={
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Dismiss getting started"
            onClick={handleDismiss}
          >
            <X className="size-4" />
          </Button>
        }
      />

      <ul className="border-line divide-line divide-y border-t">
        <li>
          <Link to="/notes" className={ROW_CLASS}>
            <RowContent
              label="Record your first note"
              why="Speak for 30 seconds; Chisos transcribes and files it."
            />
          </Link>
        </li>
        <li>
          <Link to="/notes" search={{ compose: true }} className={ROW_CLASS}>
            <RowContent
              label="Write one instead"
              why="Type it in under a minute — no microphone needed."
            />
          </Link>
        </li>
        <li>
          <button type="button" onClick={openAsk} className={ROW_CLASS}>
            <RowContent
              label="Ask one question"
              why="Ask about what you captured and open the exact source it cites."
            />
          </button>
        </li>
      </ul>

      <p className="border-line text-ink-subtle border-t px-4 py-2.5 text-xs leading-5">
        <span className="text-ink-muted font-medium">The loop:</span> Capture → Ask → open the
        source.
      </p>
    </DetailCard>
  )
}

/** Nudge after the first capture, when the empty-state checklist is gone. */
export function FirstQuestionPrompt() {
  const { userId } = useAuth()
  const { openAsk } = useAppShell()
  const [dismissed, setDismissed] = useState(
    () =>
      readFlag(scopedKey(QUESTION_PROMPT_KEY, userId)) || readFlag(scopedKey(HAS_ASKED_KEY, userId))
  )

  useEffect(() => {
    setDismissed(
      readFlag(scopedKey(QUESTION_PROMPT_KEY, userId)) || readFlag(scopedKey(HAS_ASKED_KEY, userId))
    )
  }, [userId])

  if (dismissed) return null

  const handleDismiss = () => {
    writeFlag(scopedKey(QUESTION_PROMPT_KEY, userId))
    setDismissed(true)
  }

  return (
    <DetailCard className="px-4 py-3.5">
      <div className="flex items-start gap-3">
        <span className="bg-brand-soft text-brand grid size-7 shrink-0 place-items-center rounded-md">
          <Sparkles className="size-3.5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-ink text-[13px] leading-5 font-semibold">
            You have notes. Ask one question.
          </p>
          <p className="text-ink-subtle mt-0.5 text-xs leading-5">
            Ask about something you captured this week, then open the source it cites.
          </p>
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={openAsk}>
              Try Ask
            </Button>
            <Button size="sm" variant="ghost" onClick={handleDismiss}>
              Dismiss
            </Button>
          </div>
        </div>
      </div>
    </DetailCard>
  )
}
