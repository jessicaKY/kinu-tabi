// Date-only arithmetic, independent of the browser's timezone and DST.
export function shiftInventoryMonth(month: string, offset: number): string {
  const [year, number] = month.split('-').map(Number)
  return new Date(Date.UTC(year, number - 1 + offset, 1)).toISOString().slice(0, 7)
}

export function inventoryMonthDays(month: string): (string | null)[] {
  const [year, number] = month.split('-').map(Number)
  const start = new Date(Date.UTC(year, number - 1, 1)).getUTCDay()
  const count = new Date(Date.UTC(year, number, 0)).getUTCDate()
  return Array.from({ length: Math.ceil((start + count) / 7) * 7 }, (_, index) => {
    const day = index - start + 1
    return day < 1 || day > count ? null : `${month}-${String(day).padStart(2, '0')}`
  })
}
