/**
 * The native window-controls overlay: its options, and an observation hook that
 * records what the page says the overlay actually covers.
 *
 * Two facts this module exists to keep straight:
 *
 * 1. `titleBarOverlay.height` is written in the same CSS px the renderer draws
 *    its band in — Chromium lays the cluster out against the zoomed page, so it
 *    already tracks the zoom. Multiplying by the zoom factor as well (the
 *    #81086 compensation) doubled it: a 34px band at ~140% zoom asked for 48 and
 *    drew a ~66px cluster, whose caption hover then painted over the transcript.
 *    The height is therefore passed through unscaled.
 *
 * 2. What `navigator.windowControlsOverlay.getTitlebarAreaRect()` reports is not
 *    a reliable width/height of the drawn cluster, so it cannot be used to
 *    auto-correct the overlay: on the failing client a cluster drawn ~40% taller
 *    than its band still measured as agreeing with it. The measurement is logged
 *    instead, and only a value that says the overlay is LARGER than the band by
 *    more than a rounding error is acted on.
 */
import type { BrowserWindow, WebContents } from 'electron'

import { applyTitleBarOverlay, titleBarOverlayOptions } from './titlebar-overlay-width'
import type { WindowChromeKind } from './window-chrome'

/** Everything about the hosting app this module cannot know on its own. */
export interface TitleBarOverlayHost {
  platform(): 'linux' | 'mac' | 'windows' | 'wslg'
  darwinMajor: number
  kindOf(win?: BrowserWindow): WindowChromeKind
  /** The band the native overlay must cover, in CSS px — the design intent. */
  titlebarHeight(kind: WindowChromeKind): number
  color: string
  foreground(): string | null
  dark(): boolean
  log(message: string): void
}

/** How much taller than the band the overlay must measure before we touch it. */
export const OVERLAY_SHRINK_THRESHOLD = 2

export function createTitleBarOverlay(host: TitleBarOverlayHost) {
  const options = (win?: BrowserWindow, kind: WindowChromeKind = host.kindOf(win)) =>
    titleBarOverlayOptions({
      platform: host.platform(),
      darwinMajor: host.darwinMajor,
      titlebarHeight: host.titlebarHeight(kind),
      color: host.color,
      foreground: host.foreground(),
      dark: host.dark()
    })

  return {
    options,
    /** Re-apply the overlay with whatever the current options resolve to. */
    apply: (win: BrowserWindow) => applyTitleBarOverlay(win, options(win)),
    /**
     * One renderer measurement of the titlebar area. Always logged — it is the
     * only outside view of the native cluster we get — and acted on only when
     * the overlay measures clearly taller than the band, where shrinking it by
     * the observed ratio can only help.
     */
    measure: (win: BrowserWindow, measured: unknown) => {
      const wanted = host.titlebarHeight(host.kindOf(win))
      const reported = Number(measured)

      host.log(`[wco] titlebar-area=${reported} band=${wanted}`)

      if (!Number.isFinite(reported) || reported <= wanted + OVERLAY_SHRINK_THRESHOLD) {
        return
      }

      const next = Math.max(1, Math.round(wanted * (wanted / reported)))

      host.log(`[wco] overlay measures ${reported} for a ${wanted} band — shrinking to ${next}`)
      applyTitleBarOverlay(win, { ...options(win), height: next })
    }
  }
}

/** Wire the renderer's measurement reports to `overlay.measure`. */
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
