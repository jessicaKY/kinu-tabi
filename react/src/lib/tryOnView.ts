import type { Participant } from './domain'

type View = { sessionId: string; sceneId: string }
// Read-only identifiers, scoped to member, plan, traveller and outfit. No photos,
// signed URLs, upload consent or generation authorization are persisted.
function key(uid: string, planId: string, person: Participant) {
  return 'kinu:tryon-view:' + JSON.stringify([uid, planId, person.id, person.role, person.kimonoId, person.role === 'FEMALE' ? person.beltId ?? null : null])
}
export function readTryOnView(storage: Pick<Storage, 'getItem'>, uid: string, planId: string, person: Participant): View | undefined {
  if (!uid) return
  try {
    const value = JSON.parse(storage.getItem(key(uid, planId, person)) ?? 'null')
    if (typeof value?.sessionId === 'string' && typeof value?.sceneId === 'string') return { sessionId: value.sessionId, sceneId: value.sceneId }
  } catch { /* Storage may be disabled; server history remains available. */ }
}
export function saveTryOnView(storage: Pick<Storage, 'setItem'>, uid: string, planId: string, person: Participant, view: View) {
  if (!uid || !view.sessionId) return
  try { storage.setItem(key(uid, planId, person), JSON.stringify({ sessionId: view.sessionId, sceneId: view.sceneId })) } catch { /* Browsing must remain usable. */ }
}
