type InventoryDates = {
  status: string
  availability: string
  reservations: { bookingNo?: string; status: string }[]
  allocations: { bookingNo: string; date: string; released: boolean }[]
}

// Explicit synthetic booking namespace; never classify ordinary customers by name.
const isTest = (id?: string) => !!id?.startsWith('KBTEST')

export function reservationIds(row: InventoryDates, day: string): string[] {
  return [...new Set([
    ...row.reservations.flatMap(r => r.bookingNo && !isTest(r.bookingNo) ? [r.bookingNo] : []),
    ...row.allocations.filter(a => a.date === day && !a.released && !isTest(a.bookingNo)).map(a => a.bookingNo),
  ])]
}

// Inventory-page presentation only. The API has already scoped holds to store/date.
// Keep anonymous pending holds; excluding fixtures must not free real pending orders.
export function inventoryForDate<T extends InventoryDates>(row: T, day: string): T {
  const reservations = row.reservations.filter(r => !isTest(r.bookingNo))
  const allocations = row.allocations.filter(a => !isTest(a.bookingNo))
  const reserved = reservations.length > 0 || allocations.some(a => a.date === day && !a.released)
  return { ...row, reservations, allocations,
    availability: row.status !== 'AVAILABLE' ? 'UNAVAILABLE' : reserved ? 'RESERVED' : 'AVAILABLE' }
}
