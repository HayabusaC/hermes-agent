import { describe, expect, it } from 'vitest'

import { cacheHitLabel, promptCacheUntilLabel, tokensPerSecondLabel } from '@/lib/statusbar'

const base = { calls: 0, input: 0, output: 0, total: 0 }

describe('statusbar usage readouts', () => {
  it('paints the backend cache-hit and throughput fields, and stays blank when they are absent', () => {
    // The backend omits both fields (rather than sending 0) when it has no data
    // — a provider with no cache reads, or a session before its first call.
    expect(cacheHitLabel(base)).toBe('')
    expect(tokensPerSecondLabel(base)).toBe('')

    expect(cacheHitLabel({ ...base, cache_hit_pct: 87 })).toBe('87%')
    expect(tokensPerSecondLabel({ ...base, avg_tps: 41.6 })).toBe('42 t/s')
  })
})

describe('prompt-cache deadline label', () => {
  // A learned automatic-cache window can be 33 h out, so the label has to say
  // which day: a bare '08:50' on a deadline two days away reads as this morning.
  const noon = new Date(2026, 10, 29, 12, 0, 0).getTime()
  const at = (h: number, m = 0, day = 29) => new Date(2026, 10, day, h, m, 0).getTime() / 1000

  it('shows only the clock while the deadline is today', () => {
    // Formatting follows the viewer's locale (14:32 or 02:32 PM), so assert on
    // the clock digits and on the absence of a date, not on one layout.
    const label = promptCacheUntilLabel(at(14, 32), noon)

    expect(label).toMatch(/2:32/)
    expect(label).not.toMatch(/29|11\//)
  })

  it('adds the date once the deadline crosses midnight', () => {
    const label = promptCacheUntilLabel(at(8, 50, 30), noon)

    expect(label).toMatch(/8:50/)
    expect(label).toContain('30')  // the day, so a 33 h window cannot read as this morning
  })
})
