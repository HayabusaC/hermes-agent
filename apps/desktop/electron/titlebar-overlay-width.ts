import type { BrowserWindow } from 'electron'

export const OVERLAY_FALLBACK_WIDTH = 144

export function isHexColor(value: unknown): value is string {
  return typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value)
}

interface TitleBarOverlayOptionsInput {
  platform?: 'linux' | 'mac' | 'windows' | 'wslg'
  darwinMajor?: number
  titlebarHeight?: number
  color?: string
  foreground?: string | null
  dark?: boolean
  /** Current webContents zoom factor (1 = 100%); scales the overlay height. */
  zoomFactor?: number
}

/**
 * Static pre-layout reservation (px) for the right-side native window-controls
 * overlay (min/max/close). Only a FALLBACK — once laid out the renderer reads
 * the exact width from navigator.windowControlsOverlay
 * (use-window-controls-overlay-width.ts) and uses this value only when the WCO
 * API is unavailable.
 *
 * macOS uses traffic lights positioned via trafficLightPosition, not a WCO
 * overlay, so it reserves nothing here. Every other desktop platform reserves
 * the same right-side footprint: Electron paints it on Windows/plain Linux,
 * while the renderer paints larger controls on WSLg.
 *
 * @param {{ isMac?: boolean }} opts
 */
export function nativeOverlayWidth({ isWindows = false, isWsl = false, isMac = false } = {}) {
  if (isMac) {
    return 0
  }

  return OVERLAY_FALLBACK_WIDTH
}

/**
 * Build Electron's Window Controls Overlay options for every desktop host.
 * With `titleBarStyle: hidden`, Windows and Linux show no window controls
 * unless an overlay object is provided. WSLg deliberately returns false so
 * the renderer can paint correctly scaled Windows-style controls instead.
 */
export function titleBarOverlayOptions({
  platform = 'linux',
  darwinMajor = 0,
  titlebarHeight = 0,
  color,
  foreground,
  dark = false,
  zoomFactor = 1
}: TitleBarOverlayOptionsInput = {}) {
  // Electron's Linux overlay keeps a narrow, unscaled three-button cluster
  // under WSLg. The renderer owns larger Windows-shaped controls there while
  // the host's RAIL local-move path continues to own edge dragging and Snap.
  if (platform === 'wslg') {
    return false
  }

  if (platform === 'mac') {
    return { height: macTitleBarOverlayHeight({ darwinMajor, titlebarHeight }) }
  }

  return {
    color,
    height: scaledOverlayHeight(titlebarHeight, zoomFactor),
    symbolColor: foreground || (dark ? '#f7f7f7' : '#242424')
  }
}

/** Apply refreshed options, tolerating platforms/builds without native overlays. */
export function applyTitleBarOverlay(
  win: BrowserWindow | null | undefined,
  options: ReturnType<typeof titleBarOverlayOptions>
) {
  if (!options || typeof options !== 'object') {
    return
  }

  try {
    win?.setTitleBarOverlay?.(options)
  } catch {
    // Overlay not supported on this platform/build — leave the frameless
    // titlebar as-is.
  }
}

/**
 * Scale the native window-controls overlay height with the webContents zoom
 * factor. Chromium scales the page (including the renderer's titlebar) but
 * not the native WCO buttons, so at any zoom other than 100% the fixed-height
 * overlay mismatches the titlebar it sits inside (#81086). Rounds to whole
 * pixels (the overlay API is integer-based) and never returns less than 1.
 */
export function scaledOverlayHeight(titlebarHeight: number, zoomFactor: number): number {
  if (!Number.isFinite(titlebarHeight) || titlebarHeight <= 0) {
    return titlebarHeight
  }

  const factor = Number.isFinite(zoomFactor) && zoomFactor > 0 ? zoomFactor : 1

  return Math.max(1, Math.round(titlebarHeight * factor))
}

/**
 * Height (px) at or under which the native overlay and the band it must cover
 * agree. The overlay API is integer-based, so a sub-pixel disagreement cannot be
 * expressed anyway — chasing it would only flap the height on every measurement.
 */
export const OVERLAY_FIT_TOLERANCE = 1

/**
 * Correct the native overlay height from a MEASUREMENT, never from a unit
 * assumption.
 *
 * `titleBarOverlay.height` is documented in pixels, but the cluster a window
 * actually gets is laid out by Chromium against the zoomed page, so the value
 * does not land at face value once the page is zoomed: on the shipped Windows
 * client, `round(34 * 1.4) = 48` drew a ~66px cluster inside the renderer's
 * 34px band (34 * 1.4 CSS px). The caption buttons then ran taller than the
 * titlebar, and the close button's system hover rect painted over the
 * transcript.
 *
 * The relation between what we pass and what the page shows is linear, so the
 * correction needs no knowledge of that factor at all: scale the APPLIED value
 * by the ratio between the band we want (CSS px) and the band Chromium reports
 * through `navigator.windowControlsOverlay.getTitlebarAreaRect().height` (also
 * CSS px). One round trip converges, and the rule holds whatever Electron does
 * with the unit under it.
 *
 * Returns null when the two already agree (or the input is unusable), so the
 * caller can skip a pointless `setTitleBarOverlay`.
 */
export function fitOverlayHeight({
  applied,
  measured,
  wanted
}: {
  applied: number
  measured: number
  wanted: number
}): number | null {
  if (![applied, measured, wanted].every(value => Number.isFinite(value) && value > 0)) {
    return null
  }

  if (Math.abs(measured - wanted) <= OVERLAY_FIT_TOLERANCE) {
    return null
  }

  const next = Math.round(applied * (wanted / measured))

  // A sub-pixel correction cannot be expressed (the API is integer-based) and
  // re-applying the same integer would only fight the measurement loop.
  return next > 0 && next !== Math.round(applied) ? next : null
}

// macOS Tahoe ships as Darwin 25 (Sequoia is 24); the Darwin number is truthful,
// unlike the product version which macOS reports as 16 or 26 depending on the
// build SDK.
export const MACOS_TAHOE_DARWIN_MAJOR = 25

/**
 * Height (px) to pass to `titleBarOverlay` on macOS. Tahoe (Darwin 25+)
 * miscalculates the native traffic-light position when the overlay carries a
 * nonzero height (electron#49183), shoving the lights into the left titlebar
 * tools. Return 0 there so `setWindowButtonPosition` lands them at the configured
 * inset; the renderer paints its own drag strips, so nothing is lost. Pre-Tahoe
 * keeps the full titlebar height, byte-identical.
 *
 * @param {{ darwinMajor?: number, titlebarHeight?: number }} opts
 */
export function macTitleBarOverlayHeight({ darwinMajor = 0, titlebarHeight = 0 } = {}) {
  return darwinMajor >= MACOS_TAHOE_DARWIN_MAJOR ? 0 : titlebarHeight
}
