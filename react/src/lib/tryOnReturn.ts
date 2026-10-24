import type { Job, Participant } from './domain'

// Only carry outfit and read-only gallery context. Never carry photo/consent or payment data.
export function tryOnReturnLink(path: '/looks' | '/account/generations', selection: URLSearchParams) {
  return path + '?' + new URLSearchParams({ tryOnReturn: selection.toString() })
}

export function tryOnReturnPath(raw: string | null) {
  const query = new URLSearchParams(raw ?? '')
  if (!query.get('plan')) return '/try-on'
  const safe = new URLSearchParams()
  for (const [key, value] of query) {
    if (['plan', 'role', 'kimono', 'femaleKimono', 'maleKimono', 'belt', 'city', 'from'].includes(key)
      || /^view(?:Scene|Session)\.[A-Za-z0-9_-]{1,80}$/.test(key)) safe.set(key, value)
  }
  return '/try-on?' + safe.toString()
}

export function tryOnReturnScenes(query: URLSearchParams, people: Participant[]) {
  return Object.fromEntries(people.map(person => [person.id, query.get('viewScene.' + person.id) ?? '']))
}

export function tryOnReturnSession(query: URLSearchParams, history: Job[], planId: string, person: Participant) {
  const sessionId = query.get('viewSession.' + person.id)
  return sessionId && history.some(job => job.sessionId === sessionId && job.planId === planId
    && job.participantId === person.id && job.kimonoId === person.kimonoId
    && (person.role === 'MALE' || (job.beltId ?? null) === (person.beltId ?? null))) ? sessionId : undefined
}
