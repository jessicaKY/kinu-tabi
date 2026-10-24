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

export function groupInventory<T extends { storeId: string; kind: string; resourceId: string; inventoryId: string }>(rows: T[]): { key: string; units: T[] }[] {
  const groups = new Map<string, { key: string; units: T[] }>()
  for (const row of rows) {
    const key = JSON.stringify([row.storeId, row.kind, row.resourceId || row.inventoryId])
    if (!groups.has(key)) groups.set(key, { key, units: [] })
    groups.get(key)!.units.push(row)
  }
  return [...groups.values()]
}

export function inventoryBookingState(row: {
  allocations: {bookingNo:string;date:string;released:boolean;status?:string}[]
  reservations: {bookingNo?:string;bookingStatus?:string}[]
  rentals: {bookingNo:string;returnedAt?:string}[]
}, id: string, day: string): string {
  const status=row.reservations.find(r=>r.bookingNo===id)?.bookingStatus
    ?? row.allocations.find(a=>a.bookingNo===id&&a.date===day&&!a.released)?.status
  if (status==='RETURNED'||status==='COMPLETED') return '已歸還'
  if (status==='RENTED') return '借出中'
  const rental=row.rentals.find(r=>r.bookingNo===id)
  return rental ? rental.returnedAt ? '已歸還' : '借出中' : '已預約'
}
