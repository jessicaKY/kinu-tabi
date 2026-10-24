/** Shared archive eligibility for member and store booking controls. */
export const ARCHIVABLE_BOOKING_STATUSES = ['CANCELLED', 'REDEEMED', 'RETURNED', 'COMPLETED'] as const

export function canArchiveBooking(status: string | null | undefined): boolean {
  return ARCHIVABLE_BOOKING_STATUSES.some(value => value === status)
}
