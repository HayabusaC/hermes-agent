/**
 * The native window-controls overlay: its options, and the measurement-driven
 * fit that keeps the caption cluster the height of the band it covers.
 *
 * `titleBarOverlay.height` is documented in pixels, but Chromium lays the value
 * out against the zoomed page, so it does not land at face value once the page
 * is zoomed: at ~140% a window asking for round(34 * 1.4) = 48 got a ~66px
 * cluster inside its 34px titlebar, and the close button's system hover rect
 * painted over the transcript. The renderer therefore reports the band the
 * overlay actually laid out (`navigator.windowControlsOverlay`), and the value
 * we applied is scaled by wanted/measured — see fitOverlayHeight in
 * ./titlebar-overlay-width.
 */
import type { BrowserWindow, WebContents } from 'electron'

import {
  applyTitleBarOverlay,
  fitOverlayHeight,
  scaledOverlayHeight,
  titleBarOverlayOptions
} from './titlebar-overlay-width'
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
}

export function createTitleBarOverlay(host: TitleBarOverlayHost) {
  // The fitted height per window. Absent = never corrected, which means the
  // documented computation below is still what the overlay carries.
  const fitted = new WeakMap<BrowserWindow, number>()

  const appliedHeight = (win?: BrowserWindow): number =>
    (win && fitted.get(win)) ||
    scaledOverlayHeight(host.titlebarHeight(host.kindOf(win)), win?.webContents?.getZoomFactor?.() ?? 1)

  const options = (win?: BrowserWindow, kind: WindowChromeKind = host.kindOf(win)) => {
    const base = titleBarOverlayOptions({
      platform: host.platform(),
      darwinMajor: host.darwinMajor,
      titlebarHeight: host.titlebarHeight(kind),
      color: host.color,
      foreground: host.foreground(),
      dark: host.dark(),
      zoomFactor: win?.webContents?.getZoomFactor?.()
    })

    const height = win ? fitted.get(win) : undefined

    return height && base && typeof base === 'object' ? { ...base, height } : base
  }

  return {
    options,
    /** Re-apply the overlay with whatever the current options resolve to. */
    apply: (win: BrowserWindow) => applyTitleBarOverlay(win, options(win)),
    /**
     * A new zoom or a new band invalidates the fitted value: drop it so the
     * documented guess paints first and the next measurement refits.
     */
    drop: (win: BrowserWindow) => void fitted.delete(win),
    /** One renderer measurement; a no-op while the two bands agree. */
    measure: (win: BrowserWindow, measured: unknown) => {
      const next = fitOverlayHeight({
        applied: appliedHeight(win),
        measured: Number(measured),
        wanted: host.titlebarHeight(host.kindOf(win))
      })

      if (next === null) {
        return
      }

      fitted.set(win, next)
      applyTitleBarOverlay(win, options(win))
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
