import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { SlideOver } from './SlideOver'

describe('SlideOver', () => {
  it('does not steal Tab from an open confirmation dialog', () => {
    render(
      <>
        <SlideOver isOpen onClose={() => {}} title="Note">
          <button type="button">Drawer action</button>
        </SlideOver>
        <div data-slot="dialog-content" data-state="open">
          <button type="button">Discard</button>
        </div>
      </>
    )

    const discard = screen.getByRole('button', { name: 'Discard' })
    discard.focus()

    fireEvent.keyDown(window, { key: 'Tab' })

    expect(document.activeElement).toBe(discard)
  })
})
