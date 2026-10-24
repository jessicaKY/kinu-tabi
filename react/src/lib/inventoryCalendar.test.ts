import { describe, expect, it } from 'vitest'
import { inventoryMonthDays, shiftInventoryMonth } from './inventoryCalendar'

describe('inventory month picker', () => {
  it('moves across years in both directions', () => {
    expect(shiftInventoryMonth('2026-12', 1)).toBe('2027-01')
    expect(shiftInventoryMonth('2026-01', -1)).toBe('2025-12')
  })
  it('places October 2026 first on Thursday and has 31 selectable dates', () => {
    const days = inventoryMonthDays('2026-10')
    expect(days.slice(0, 4)).toEqual([null, null, null, null])
    expect(days[4]).toBe('2026-10-01')
    expect(days.filter(Boolean)).toHaveLength(31)
    expect(days.at(-1)).toBe('2026-10-31')
  })
  it('handles leap and non-leap February', () => {
    expect(inventoryMonthDays('2028-02').filter(Boolean).at(-1)).toBe('2028-02-29')
    expect(inventoryMonthDays('2026-02').filter(Boolean).at(-1)).toBe('2026-02-28')
    expect(inventoryMonthDays('2100-02').filter(Boolean)).toHaveLength(28)
  })
  it('pads six-week months without adding selectable adjacent-month dates', () => {
    const days = inventoryMonthDays('2026-08')
    expect(days).toHaveLength(42)
    expect(days.filter(Boolean)).toHaveLength(31)
    expect(days.at(-1)).toBeNull()
  })
})
