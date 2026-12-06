import { useEffect, useRef, useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { copyText } from '@/lib/note-export'
import { Button } from './ui/button'

type CopyState = 'idle' | 'copying' | 'copied' | 'error'

interface CopyForAiButtonProps {
  className?: string
  size?: 'sm' | 'lg'
  variant?: 'outline' | 'ghost'
}

/**
 * Copies the clean Markdown product overview (`/product.md`) for pasting into
 * an AI assistant. This is the "Copy for AI" UX bridge from AEO: rendered HTML
 * carries navigation noise, while the Markdown file is compact and parseable.
 */
export function CopyForAiButton({
  className,
  size = 'lg',
  variant = 'outline',
}: CopyForAiButtonProps) {
  const [state, setState] = useState<CopyState>('idle')
  const timerRef = useRef<number | null>(null)

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearTimeout(timerRef.current)
    }
  }, [])

  const resetLater = () => {
    if (timerRef.current) window.clearTimeout(timerRef.current)
    timerRef.current = window.setTimeout(() => setState('idle'), 2500)
  }

  const handleCopy = async () => {
    if (state === 'copying') return
    setState('copying')

    try {
      const response = await fetch('/product.md', { headers: { Accept: 'text/markdown' } })
      if (!response.ok) throw new Error(`Could not load product.md (${response.status})`)

      const markdown = await response.text()
      const copied = await copyText(markdown)
      if (!copied) throw new Error('Clipboard unavailable')

      setState('copied')
    } catch {
      setState('error')
    } finally {
      resetLater()
    }
  }

  const label =
    state === 'copied'
      ? 'Copied for AI'
      : state === 'copying'
        ? 'Copying…'
        : state === 'error'
          ? 'Copy failed'
          : 'Copy for AI'

  return (
    <span className={className}>
      <Button
        type="button"
        variant={variant}
        size={size}
        onClick={handleCopy}
        disabled={state === 'copying'}
        aria-label="Copy a clean Markdown overview of Chisos for an AI assistant"
      >
        {state === 'copied' ? <Check aria-hidden /> : <Copy aria-hidden />}
        {label}
      </Button>
      <span className="sr-only" role="status" aria-live="polite">
        {state === 'copied'
          ? 'Chisos product overview copied as Markdown.'
          : state === 'error'
            ? 'Could not copy the Markdown overview. You can open /product.md instead.'
            : ''}
      </span>
    </span>
  )
}
