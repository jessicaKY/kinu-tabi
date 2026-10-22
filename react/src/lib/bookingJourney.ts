import { participantsFor, planCities, validateParticipants, type Draft, type Participant, type Plan } from './domain'
import type { Quote } from './bookingQuote'

export type BookingJourney = {
  id: string
  returnTo: string
  draft: Draft
  step: number
  stepVersion?: number
  quote: Quote | null
  selection?: { planId: string; participants: Participant[] }
}

const key = (owner: string, id: string) => `kinu:journey:${owner}:${id}`

export function bookingStep(step: number, version?: number): number | null {
  if (!Number.isInteger(step) || step < 0 || step > (version === 2 ? 5 : 6)) return null
  return version === 2 ? step : [0, 1, 0, 2, 3, 4, 5][step]
}

export function readJourney(owner: string, id: string | null, storage: Pick<Storage, 'getItem'> = sessionStorage): BookingJourney | null {
  if (!id) return null
  try {
    const value: BookingJourney = JSON.parse(storage.getItem(key(owner, id)) ?? 'null')
    if (!value || value.id !== id || !value.returnTo.startsWith('/booking?') || value.returnTo.includes('\\')) return null
    validateParticipants(value.draft.participants)
    const step = bookingStep(value.step, value.stepVersion)
    if (step === null) return null
    return { ...value, step, stepVersion: 2 }
  } catch { return null }
}

export function saveJourney(owner: string, journey: BookingJourney, storage: Pick<Storage, 'setItem'> = sessionStorage) {
  storage.setItem(key(owner, journey.id), JSON.stringify({ ...journey, stepVersion: 2 }))
}

export function removeJourney(owner: string, id: string, storage: Pick<Storage, 'removeItem'> = sessionStorage) {
  storage.removeItem(key(owner, id))
}

export function journeyLink(path: string, id: string) {
  const [pathname, search = ''] = path.split('?')
  const params = new URLSearchParams(search)
  params.set('bookingReturn', id)
  return pathname + '?' + params.toString()
}

export function freshBooking(plan: Plan, email = ''): Draft {
  return { planId: plan.id, city: plan.city.toLowerCase(), storeId: '', date: '', slot: '', participants: participantsFor(plan), photography: false, name: '', email, phone: '', acceptedPolicy: false }
}

export type BookingDraftCache = { draft: Draft; step: number; entryKey?: string; stepVersion?: number; lookLoaded?: boolean }

export function bookingEntryKey(planId: string, params: URLSearchParams) {
  const entry = new URLSearchParams({ plan: planId })
  for (const key of ['city', 'storeId', 'role', 'kimono', 'femaleKimono', 'maleKimono', 'belt', 'lookId']) {
    const value = params.get(key)
    if (value !== null) entry.set(key, value)
  }
  return entry.toString()
}

export function resolveBookingEntry(initial: Draft, saved: BookingDraftCache | null, entryKey: string, startFresh = false) {
  const legacyResume = saved?.entryKey === undefined && new URLSearchParams(entryKey).size === 1
  const resume = saved && !startFresh && (saved.entryKey === entryKey || legacyResume)
  return resume
    ? { draft: { ...initial, ...saved.draft, acceptedPolicy: false }, step: bookingStep(saved.step, saved.stepVersion) ?? 0 }
    : { draft: initial, step: 0 }
}

export function preferredBookingStore(plan: Plan, stores: { id: string; city: string }[], city: string | null, storeId: string | null) {
  const allowed = stores.filter(store => planCities(plan).includes(store.city.toLowerCase()) && (!plan.storeIds || plan.storeIds.includes(store.id)))
  const explicit = allowed.find(store => store.id === storeId)
  if (explicit) return explicit
  const matches = allowed.filter(store => store.city.toLowerCase() === city)
  return matches.length === 1 ? matches[0] : undefined
}

export function changeBookingStore(draft: Draft, store: { id: string; city: string }): Draft {
  return { ...draft, storeId: store.id, city: store.city.toLowerCase(), date: '', slot: '', acceptedPolicy: false }
}

export function changeBookingParty(draft: Draft, count: number, plan: Plan): Draft {
  if (!Number.isInteger(count) || count < (plan.kind === 'COUPLE' ? 2 : 1) || count > 3) return draft
  const participants = draft.participants.slice(0, count)
  while (participants.length < count) participants.push({ id: 'guest_' + (participants.length + 1), role: 'FEMALE', kimonoId: '', beltId: null })
  return { ...draft, participants, slot: '', acceptedPolicy: false }
}

export function sameSelection(a: { planId: string; participants: Participant[] }, b: { planId: string; participants: Participant[] }) {
  return a.planId === b.planId && JSON.stringify(a.participants.map(p => [p.id, p.role, p.kimonoId, p.beltId])) === JSON.stringify(b.participants.map(p => [p.id, p.role, p.kimonoId, p.beltId]))
}

export function applyJourneySelection(journey: BookingJourney, plan: Plan): Draft {
  const selection = journey.selection
  if (!selection || selection.planId !== plan.id) return journey.draft
  validateParticipants(selection.participants)
  const city = planCities(plan).includes(journey.draft.city) ? journey.draft.city : plan.city.toLowerCase()
  return { ...journey.draft, planId: plan.id, city, participants: selection.participants, acceptedPolicy: false,
    ...(city !== journey.draft.city ? { storeId: '', date: '', slot: '' } : {}) }
}
