import { validateParticipants } from './domain'
import type { BookingDraftCache } from './bookingJourney'

const prefix = 'kinu:booking-auth:'
export function saveBookingAuthReturn(id: string, owner: string, entry: BookingDraftCache, storage: Pick<Storage, 'setItem'> = sessionStorage) {
  storage.setItem(prefix + id, JSON.stringify({ owner, entry }))
}

// This one-time, tab-local handoff is explicit: ordinary guest cache keeps its existing privacy rules.
export function takeBookingAuthReturn(id: string | null, owner: string, planId: string, entryKey: string, storage: Pick<Storage, 'getItem' | 'removeItem'> = sessionStorage): BookingDraftCache | null {
  if (!id) return null
  const key = prefix + id
  try {
    const value = JSON.parse(storage.getItem(key) ?? 'null')
    if (!value) return null
    if (value.owner !== 'guest' && value.owner !== owner) return null
    const entry: BookingDraftCache = value.entry
    if (!entry || entry.entryKey !== entryKey || entry.draft?.planId !== planId || entry.stepVersion !== 2 || !Number.isInteger(entry.step) || entry.step < 0 || entry.step > 5) return null
    validateParticipants(entry.draft.participants)
    storage.removeItem(key)
    return entry
  } catch { return null }
}
