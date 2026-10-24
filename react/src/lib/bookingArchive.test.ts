import { describe, expect, it } from 'vitest'
import { canArchiveBooking } from './bookingArchive'

describe('shared booking archive eligibility', () => {
  it('allows cancelled, redeemed, returned and completed bookings', () => {
    for (const status of ['CANCELLED','REDEEMED','RETURNED','COMPLETED']) expect(canArchiveBooking(status)).toBe(true)
  })
  it('rejects active rentals, unfinished bookings and unknown states', () => {
    for (const status of ['CONFIRMED','CHECKED_IN','RENTED','NO_SHOW','PENDING','UNKNOWN','',null,undefined]) expect(canArchiveBooking(status)).toBe(false)
  })
})
