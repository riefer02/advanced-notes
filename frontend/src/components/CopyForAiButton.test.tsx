import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import { CopyForAiButton } from './CopyForAiButton'

const writeText = vi.fn()

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(navigator, 'clipboard')
  writeText.mockReset()
})

function stubClipboard() {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  })
}

describe('CopyForAiButton', () => {
  it('copies the clean Markdown overview', async () => {
    stubClipboard()
    writeText.mockResolvedValue(undefined)
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        text: () => Promise.resolve('# Chisos\n\nProduct overview.'),
      })
    )

    render(<CopyForAiButton />)
    fireEvent.click(screen.getByRole('button', { name: /copy a clean markdown/i }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /copy a clean markdown/i })).toHaveTextContent(
        'Copied for AI'
      )
    })
    expect(writeText).toHaveBeenCalledWith('# Chisos\n\nProduct overview.')
  })

  it('reports a failure when the Markdown cannot be fetched', async () => {
    stubClipboard()
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))

    render(<CopyForAiButton />)
    fireEvent.click(screen.getByRole('button', { name: /copy a clean markdown/i }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /copy a clean markdown/i })).toHaveTextContent(
        'Copy failed'
      )
    })
    expect(writeText).not.toHaveBeenCalled()
  })
})
