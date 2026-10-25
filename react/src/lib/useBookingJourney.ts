import { useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useAuth } from './auth'
import { journeyLink, readJourney, saveJourney, removeJourney } from './bookingJourney'

export function useBookingJourney() {
  const auth = useAuth()
  const [params] = useSearchParams()
  const owner = auth.user?.uid ?? 'guest'
  const id = params.get('bookingReturn')
  const memberJourney = readJourney(owner, id)
  const journey = memberJourney ?? (auth.user ? readJourney('guest', id) : null)
  useEffect(() => {
    if (auth.user && journey && !memberJourney) {
      try { saveJourney(owner, journey); removeJourney('guest', journey.id) } catch { /* Keep the guest copy if storage is unavailable. */ }
    }
  }, [owner, id])
  return {
    owner, journey,
    returnTo: journey ? journeyLink(journey.returnTo, journey.id) : null,
    onward: (path: string) => journey ? journeyLink(path, journey.id) : path,
  }
}
