/**
 * The native window-controls overlay: its options, and the fit that sizes the
 * caption cluster to the app's own top chrome.
 *
 * The height `titleBarOverlay` gets must equal the band the renderer actually
 * paints, and that band is NOT a constant: the classic shell draws a 34px
 * titlebar, while the redesign seats its chat bar under a small inset. Passing
 * one design constant for both made the cluster taller than the bar — on the
 * failing client the overlay was 60 CSS px against a ~48px chat bar, so the
 * close button's system hover painted the caption area's full height over the
 * transcript.
 *
 * The renderer therefore reports the real number: the top edge of the
 * transcript viewport, i.e. exactly how far the app's chrome reaches down. That
 * measurement is in CSS px — the unit the overlay height takes — so it is
 * applied as-is.
 *
 * Zoom is not a factor either way: `titleBarOverlay.height` is written in the
 * same CSS px the renderer draws in, and Chromium already lays the cluster out
 * against the zoomed page. Multiplying by the zoom factor (the #81086
 * compensation) double-scaled it and is gone.
 */
import type { BrowserWindow, WebContents } from 'electron'

import { applyTitleBarOverlay, titleBarOverlayOptions } from './titlebar-overlay-width'
import type { WindowChromeKind } from './window-chrome'

/** Everything about the hosting app this module cannot know on its own. */
export interface TitleBarOverlayHost {
  platform(): 'linux' | 'mac' | 'windows' | 'wslg'
  darwinMajor: number
  kindOf(win?: BrowserWindow): WindowChromeKind
  /** Fallback band for a window that never reports, in CSS px. */
  titlebarHeight(kind: WindowChromeKind): number
  color: string
  foreground(): string | null
  dark(): boolean
  log(message: string): void
}

/** Sanity bounds for a reported chrome height. */
export const OVERLAY_HEIGHT_MIN = 24
export const OVERLAY_HEIGHT_MAX = 120

export function createTitleBarOverlay(host: TitleBarOverlayHost) {
  // The chrome height the renderer measured, per window. Absent = never reported.
  const chromeHeight = new WeakMap<BrowserWindow, number>()

  const options = (win?: BrowserWindow, kind: WindowChromeKind = host.kindOf(win)) =>
    titleBarOverlayOptions({
      platform: host.platform(),
      darwinMajor: host.darwinMajor,
      titlebarHeight: (win && chromeHeight.get(win)) || host.titlebarHeight(kind),
      color: host.color,
      foreground: host.foreground(),
      dark: host.dark()
    })

  return {
    options,
    /** Re-apply the overlay with whatever the options currently resolve to. */
    apply: (win: BrowserWindow) => applyTitleBarOverlay(win, options(win)),
    /**
     * The renderer's chrome height in CSS px — applied so the caption cluster
     * ends exactly where the app's top bar ends.
     */
    measure: (win: BrowserWindow, reported: unknown) => {
      const value = Math.round(Number(reported))

      if (!Number.isFinite(value) || value < OVERLAY_HEIGHT_MIN || value > OVERLAY_HEIGHT_MAX) {
        host.log(`[wco] ignoring chrome height ${String(reported)}`)

        return
      }

      if (value === chromeHeight.get(win)) {
        return
      }

      host.log(`[wco] chrome=${value} (was ${chromeHeight.get(win) ?? 'default'})`)
      chromeHeight.set(win, value)
      applyTitleBarOverlay(win, options(win))
    }
  }
}

/** Wire the renderer's chrome-height reports to `overlay.measure`. */
export function registerTitleBarOverlayFit(
  ipcMain: { on: (channel: string, listener: (event: { sender: WebContents }, measured: unknown) => void) => unknown },
  resolveWindow: (sender: WebContents) => BrowserWindow | null | undefined,
  overlay: ReturnType<typeof createTitleBarOverlay>
): void {
  ipcMain.on('hermes:window-controls-overlay-fit', (event, measured) => {
    const win = resolveWindow(event.sender)

    if (win && !win.isDestroyed()) {
      overlay.measure(win, measured)
    }
  })
}
