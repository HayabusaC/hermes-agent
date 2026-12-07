// @vitest-environment jsdom
import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { measureChromeHeight, useWindowControlsOverlayFit } from './use-window-controls-overlay-fit'

const rectOf = (top: number) =>
  ({
    top,
    bottom: 800,
    height: 800 - top,
    left: 0,
    right: 1200,
    width: 1200,
    x: 0,
    y: top,
    toJSON: () => ({})
  }) as DOMRect

/** A node standing in for the transcript viewport, with a settable top edge. */
function fakeViewport(top: number) {
  const node = document.createElement('div')

  node.setAttribute('data-slot', 'aui_thread-viewport')
  node.getBoundingClientRect = () => rectOf(top)
  document.body.appendChild(node)

  return {
    node,
    setTop(next: number) {
      node.getBoundingClientRect = () => rectOf(next)
    }
  }
}

const flush = () => act(async () => void (await new Promise(resolve => setTimeout(resolve, 120))))

describe('measureChromeHeight', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  it('is the transcript viewport top edge, rounded', () => {
    fakeViewport(48.4)

    expect(measureChromeHeight()).toBe(48)
  })

  it('is null without a laid-out viewport', () => {
    expect(measureChromeHeight()).toBeNull()

    fakeViewport(6)
    expect(measureChromeHeight()).toBeNull()
  })
})

describe('useWindowControlsOverlayFit', () => {
  const report = vi.fn()

  beforeEach(() => {
    document.body.innerHTML = ''
    report.mockClear()
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: {
        windowControls: {
          custom: false,
          minimize: vi.fn(),
          toggleMaximize: vi.fn(),
          close: vi.fn(),
          reportOverlayHeight: report
        }
      }
    })
  })

  it('reports the chrome height on mount and again only when it changes', async () => {
    const viewport = fakeViewport(48)

    render(<Probe />)
    await flush()

    expect(report).toHaveBeenCalledTimes(1)
    expect(report).toHaveBeenCalledWith(48)

    // A shell change moves the bar, and main gets the new number.
    act(() => viewport.setTop(34))
    window.dispatchEvent(new Event('resize'))
    await flush()

    expect(report).toHaveBeenLastCalledWith(34)
    expect(report).toHaveBeenCalledTimes(2)

    // Same height again: stay quiet.
    window.dispatchEvent(new Event('resize'))
    await flush()

    expect(report).toHaveBeenCalledTimes(2)
  })

  it('stays silent when the bridge has no reporter', async () => {
    Object.defineProperty(window, 'hermesDesktop', { configurable: true, value: {} })
    fakeViewport(48)

    render(<Probe />)
    await flush()

    expect(report).not.toHaveBeenCalled()
  })
})

function Probe() {
  useWindowControlsOverlayFit()

  return null
}
