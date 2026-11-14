import type { RentalUnit } from './rentalSelection'

export type PreparationUnit = RentalUnit & {
  status: string
  storeName?: string
  rentals?: { id: string; returnedAt?: string | null }[]
  audits?: { action: string; createdAt: string; details?: { new?: string } }[]
}

// Inventory can be reused by later bookings. A current CLEANING status alone
// must never reopen preparation for an already completed, older rental.
export function needsReturnedPreparation(unit: PreparationUnit, rentalId: string) {
  if (!rentalId || !['CLEANING', 'MAINTENANCE'].includes(unit.status)) return false
  // The API orders rentals by started_at descending, then camel-cases response fields.
  const rental = unit.rentals?.[0]
  if (rental?.id !== rentalId || !rental.returnedAt || !unit.audits) return false
  const returnedAt = Date.parse(rental.returnedAt)
  if (!Number.isFinite(returnedAt)) return false
  return !unit.audits.some(event => event.action === 'INVENTORY_STATE'
    && ['AVAILABLE', 'INACTIVE', 'RENTED'].includes(event.details?.new ?? '')
    && Date.parse(event.createdAt) >= returnedAt)
}
