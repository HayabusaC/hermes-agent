import { useEffect } from 'react'

// Report how far the app's own top chrome reaches down, so the native
// window-controls overlay can be sized to end exactly where it does.
//
// The height handed to `titleBarOverlay` is a design constant per shell (34 for
// the classic titlebar, 60 for the redesign's header), but what actually gets
// painted is the rendered bar: on the failing client the overlay covered 60 CSS
// px while the chat bar ended at ~48, so the caption cell — and its hover — hung
// over the first line of the transcript. The transcript viewport's top edge IS
// that boundary, in CSS px, and the overlay height takes CSS px.
//
// `navigator.windowControlsOverlay.getTitlebarAreaRect()` is deliberately not
// used: it reports the overlay's own height, so it can never reveal that the
// overlay is taller than the bar (the client log showed it agreeing at 60 while
// the bar was shorter).

const VIEWPORT_SELECTOR = '[data-slot="aui_thread-viewport"]'

/** Chrome height (CSS px) — the transcript viewport's top edge, or null pre-layout. */
export function measureChromeHeight(doc: Document = document): number | null {
  const viewport = doc.querySelector(VIEWPORT_SELECTOR)
  const top = viewport?.getBoundingClientRect().top ?? 0

  if (top < 20) {
    return null
  }

  return Math.round(top)
}

/**
 * Keep the native overlay the height of the app's top chrome: report on mount
 * (and once the first layout settles), on window resize, and whenever the
 * chrome's own box changes. Only a changed value is sent, so the correction
 * settles instead of looping.
 */
export function useWindowControlsOverlayFit(): void {
  useEffect(() => {
    const report = window.hermesDesktop?.windowControls?.reportOverlayHeight

    if (!report) {
      return
    }

    let sent: number | null = null
    let timer: number | null = null

    const flush = () => {
      timer = null
      const height = measureChromeHeight()

      if (height === null || height === sent) {
        return
      }

      sent = height
      report(height)
    }

    const schedule = () => {
      if (timer === null) {
        timer = window.setTimeout(flush, 60)
      }
    }

    const viewport = document.querySelector(VIEWPORT_SELECTOR)
    const observer = typeof ResizeObserver !== 'undefined' && viewport ? new ResizeObserver(schedule) : null

    observer?.observe(viewport as Element)
    window.addEventListener('resize', schedule)

    schedule()
    // The chrome can move once fonts/metrics settle or a session opens.
    const late = window.setTimeout(schedule, 800)

    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', schedule)
      window.clearTimeout(late)

      if (timer !== null) {
        window.clearTimeout(timer)
      }
    }
  }, [])
}
