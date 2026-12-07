import { useEffect } from 'react'

// Report the titlebar area Chromium ACTUALLY laid out for the native
// min/max/close cluster, so the main process can size the overlay from a
// measurement instead of a unit assumption.
//
// Why a sensor and not a calculation: `titleBarOverlay.height` is documented in
// pixels, but the cluster a window gets is laid out against the zoomed page, so
// the value does not land at face value once the page is zoomed (measured on the
// shipped Windows client: 48 passed for a 34px band drew a ~66px cluster). The
// caption buttons then ran taller than the titlebar and the close button's
// system hover rect painted over the transcript.
//
// `navigator.windowControlsOverlay.getTitlebarAreaRect()` reports that laid-out
// band in CSS px — the same space as the band height main wants to cover — and
// its relation to the passed value is linear, so main converges in one step
// (see fitOverlayHeight there). Nothing here has to know the zoom factor.

interface WindowControlsOverlayLike {
  visible: boolean
  getTitlebarAreaRect: () => DOMRect
  addEventListener: (type: 'geometrychange', cb: () => void) => void
  removeEventListener: (type: 'geometrychange', cb: () => void) => void
}

const overlay = () =>
  (navigator as Navigator & { windowControlsOverlay?: WindowControlsOverlayLike }).windowControlsOverlay ?? null

/** Titlebar-area height (CSS px) the overlay reports, or null before layout. */
export function measureTitlebarAreaHeight(wco: WindowControlsOverlayLike | null = overlay()): number | null {
  const rect = wco?.visible ? wco.getTitlebarAreaRect() : null
  const height = rect?.height ?? 0

  return height > 0 ? Math.round(height * 100) / 100 : null
}

/**
 * Keep main's overlay height in step with what Chromium laid out: report on
 * mount, on overlay geometry changes (maximize/restore, DPI, an applied
 * correction) and on window resize. Only a CHANGED measurement is sent, so the
 * correction round trip settles instead of looping.
 */
export function useWindowControlsOverlayFit(): void {
  useEffect(() => {
    const wco = overlay()
    const report = window.hermesDesktop?.windowControls?.reportOverlayHeight

    if (!wco || !report) {
      return
    }

    let reported: number | null = null
    let timer: number | null = null

    const flush = () => {
      timer = null
      const height = measureTitlebarAreaHeight(wco)

      if (height === null || height === reported) {
        return
      }

      reported = height
      report(height)
    }

    // Coalesce the burst of geometry events a single layout change fires.
    const schedule = () => {
      if (timer === null) {
        timer = window.setTimeout(flush, 50)
      }
    }

    wco.addEventListener('geometrychange', schedule)
    window.addEventListener('resize', schedule)
    schedule()

    return () => {
      wco.removeEventListener('geometrychange', schedule)
      window.removeEventListener('resize', schedule)

      if (timer !== null) {
        window.clearTimeout(timer)
      }
    }
  }, [])
}
