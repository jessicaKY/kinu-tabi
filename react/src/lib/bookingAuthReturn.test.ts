import { describe, it, expect } from 'vitest'
import { saveBookingAuthReturn, takeBookingAuthReturn } from './bookingAuthReturn'
import type { BookingDraftCache } from './bookingJourney'

const entry: BookingDraftCache = { step: 5, stepVersion: 2, entryKey: 'plan=p&city=tokyo&kimono=f1', lookLoaded: true,
  draft: { planId: 'p', city: 'tokyo', storeId: 'store-a', date: '2026-11-05', slot: '09:30', participants: [{ id: 'f', role: 'FEMALE', kimonoId: 'f1', beltId: 'b1' }, { id: 'm', role: 'MALE', kimonoId: 'm1', beltId: null }], photography: true, name: 'Test guest', email: 'guest@example.invalid', phone: '+886900000000', acceptedPolicy: false } }
function storage() { const values = new Map<string, string>(); return { values, getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value) }, removeItem: (key: string) => { values.delete(key) } } }
describe('explicit booking sign-in return', () => {
 it('restores the original step, contacts and every selection once, independently of an older member draft', () => {
  const s = storage(); s.setItem('kinu:draft:member', JSON.stringify({ draft: { name: 'Old member draft' } }))
  saveBookingAuthReturn('resume', 'guest', entry, s)
  expect(takeBookingAuthReturn('resume', 'member', 'p', entry.entryKey!, s)).toEqual(entry)
  expect(takeBookingAuthReturn('resume', 'member', 'p', entry.entryKey!, s)).toBeNull()
  expect(JSON.parse(s.getItem('kinu:draft:member')!).draft.name).toBe('Old member draft')
 })
 it('preserves any of the six original steps', () => {
  for (let step = 0; step < 6; step++) { const s = storage(); saveBookingAuthReturn('r', 'guest', { ...entry, step }, s); expect(takeBookingAuthReturn('r', 'member', 'p', entry.entryKey!, s)?.step).toBe(step) }
 })
 it('does not restore a different member, plan or incoming selection', () => {
  const s = storage(); saveBookingAuthReturn('r', 'member-a', entry, s)
  expect(takeBookingAuthReturn('r', 'member-b', 'p', entry.entryKey!, s)).toBeNull()
  expect(takeBookingAuthReturn('r', 'member-a', 'other-plan', entry.entryKey!, s)).toBeNull()
  expect(takeBookingAuthReturn('r', 'member-a', 'p', 'plan=p&city=kyoto', s)).toBeNull()
  expect(takeBookingAuthReturn('r', 'member-a', 'p', entry.entryKey!, s)).toEqual(entry)
 })
 it('keeps handoffs scoped to the same browser tab storage', () => {
  const original = storage(), otherTab = storage(); saveBookingAuthReturn('r', 'guest', entry, original)
  expect(takeBookingAuthReturn('r', 'm', 'p', entry.entryKey!, otherTab)).toBeNull()
  expect(takeBookingAuthReturn('r', 'm', 'p', entry.entryKey!, original)).toEqual(entry)
 })
 it('rejects missing, corrupt or invalid step/participant data', () => {
  const s = storage(); expect(takeBookingAuthReturn(null, 'm', 'p', entry.entryKey!, s)).toBeNull()
  s.setItem('kinu:booking-auth:r', '{'); expect(takeBookingAuthReturn('r', 'm', 'p', entry.entryKey!, s)).toBeNull()
  for (const bad of [{ ...entry, step: 6 }, { ...entry, draft: { ...entry.draft, participants: [] } }]) {
   saveBookingAuthReturn('r', 'guest', bad, s); expect(takeBookingAuthReturn('r', 'm', 'p', entry.entryKey!, s)).toBeNull()
  }
 })
})
