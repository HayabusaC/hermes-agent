import { useEffect } from 'react'

// Report the titlebar area Chromium laid out for the native min/max/close
// cluster. Main logs it (the only outside view of the native cluster we get)
// and shrinks the overlay only if it measures clearly taller than the band.
//
// The overlay height itself is passed as plain CSS px — Chromium lays the
// cluster out against the zoomed page, so a value that was ALSO multiplied by
// the zoom factor drew a 34px band a ~66px cluster at 140%, and the caption
// hover painted over the transcript. This measurement is not a faithful size of
// that cluster (it can agree with the band while the cluster is 40% taller), so
// it is never used to "fit" the height on its own.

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
