// @vitest-environment jsdom
import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { measureTitlebarAreaHeight, useWindowControlsOverlayFit } from './use-window-controls-overlay-fit'

type Listener = () => void

function fakeOverlay(height: number) {
  const listeners = new Set<Listener>()
  const rect = { height } as DOMRect

  return {
    listeners,
    overlay: {
      visible: true,
      getTitlebarAreaRect: () => rect,
      addEventListener: (_type: 'geometrychange', cb: Listener) => listeners.add(cb),
      removeEventListener: (_type: 'geometrychange', cb: Listener) => listeners.delete(cb)
    },
    setHeight(next: number) {
      ;(rect as { height: number }).height = next
      listeners.forEach(cb => cb())
    }
  }
}

const flush = () => act(async () => void (await new Promise(resolve => setTimeout(resolve, 90))))

describe('measureTitlebarAreaHeight', () => {
  it('reports the laid-out titlebar height rounded to 0.01px', () => {
    const { overlay } = fakeOverlay(66.666)

    expect(measureTitlebarAreaHeight(overlay)).toBe(66.67)
  })

  it('returns null without a visible overlay or before layout', () => {
    const { overlay } = fakeOverlay(0)

    expect(measureTitlebarAreaHeight(overlay)).toBeNull()
    expect(measureTitlebarAreaHeight({ ...overlay, visible: false })).toBeNull()
    expect(measureTitlebarAreaHeight(null)).toBeNull()
  })
})

describe('useWindowControlsOverlayFit', () => {
  const report = vi.fn()

  beforeEach(() => {
    report.mockClear()
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { windowControls: { custom: false, minimize: vi.fn(), toggleMaximize: vi.fn(), close: vi.fn(), reportOverlayHeight: report } }
    })
  })

  afterEach(() => {
    Reflect.deleteProperty(navigator, 'windowControlsOverlay')
  })

  it('reports the measured band on mount and again only when it changes', async () => {
    const fake = fakeOverlay(66)
    Object.defineProperty(navigator, 'windowControlsOverlay', { configurable: true, value: fake.overlay })

    render(<Probe />)
    await flush()

    expect(report).toHaveBeenCalledTimes(1)
    expect(report).toHaveBeenCalledWith(66)

    // Main corrects the overlay and Chromium re-lays it out at the wanted height.
    act(() => fake.setHeight(34))
    await flush()

    expect(report).toHaveBeenCalledTimes(2)
    expect(report).toHaveBeenLastCalledWith(34)

    // Same geometry again (e.g. a resize that changes nothing): stay quiet.
    window.dispatchEvent(new Event('resize'))
    await flush()

    expect(report).toHaveBeenCalledTimes(2)
  })

  it('stays silent when the platform exposes no overlay', async () => {
    render(<Probe />)
    await flush()

    expect(report).not.toHaveBeenCalled()
  })
})

function Probe() {
  useWindowControlsOverlayFit()

  return null
}
