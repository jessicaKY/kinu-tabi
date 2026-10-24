import { describe, expect, it } from 'vitest'
import { selectionFromQuery, selectionQuery } from './catalogApi'
import { tryOnGallery } from './tryOnGallery'
import { tryOnReturnLink, tryOnReturnPath, tryOnReturnScenes, tryOnReturnSession } from './tryOnReturn'
import type { Job, Participant, Plan } from './domain'
const single = { id: 'plan-outdoor', kind: 'SINGLE', role: 'FEMALE' } as Plan
const couple = { id: 'plan-couple', kind: 'COUPLE', role: 'FEMALE' } as Plan
const person: Participant = { id: 'guest_1', role: 'FEMALE', kimonoId: 'tryon-f2', beltId: 'pink' }
const job = (id: string, sessionId: string, kind: Job['kind'], sceneId?: string): Job => ({
  jobId: id, sessionId, kind, planId: single.id, participantId: person.id, kimonoId: person.kimonoId,
  beltId: person.beltId, status: 'SUCCEEDED', imageUrl: '/images/' + id,
  ...(sceneId ? { editReference: { parentJobId: 'base', sceneId } } : {}),
})
function returnThroughMemberPages(selection: URLSearchParams) {
  const looks = new URL(tryOnReturnLink('/looks', selection), 'https://example.test')
  const generations = new URL('/account/generations?' + looks.searchParams, looks.origin)
  return new URL(tryOnReturnPath(generations.searchParams.get('tryOnReturn')), looks.origin).searchParams
}
describe('try-on collection → generations → return', () => {
  it('restores a model outfit with no generated image or plan-detail marker', () => {
    const query = selectionQuery(single, [person]); query.set('city', 'tokyo')
    const returned = returnThroughMemberPages(query)
    expect(selectionFromQuery(single, returned)).toEqual([person])
    expect(returned.get('city')).toBe('tokyo')
    expect(tryOnReturnSession(returned, [], single.id, person)).toBeUndefined()
  })
  it('keeps the viewed scene and result session instead of choosing a newer session', () => {
    const query = selectionQuery(single, [person]); query.set('viewSession.guest_1', 'viewed'); query.set('viewScene.guest_1', 'scene-sakura')
    const history = [job('newer', 'newer', 'TRY_ON'), job('sakura', 'viewed', 'SCENE', 'scene-sakura'), job('base', 'viewed', 'TRY_ON')]
    const returned = returnThroughMemberPages(query)
    const gallery = tryOnGallery(history, undefined, single.id, person, tryOnReturnSession(returned, history, single.id, person))
    expect(gallery.base?.jobId).toBe('base')
    expect(gallery.scenes.get(tryOnReturnScenes(returned, [person])[person.id])?.jobId).toBe('sakura')
    expect(returned.has('photoId')).toBe(false)
    expect(returned.has('consent')).toBe(false)
  })
  it('keeps female and male selections and scene choices separate', () => {
    const people: Participant[] = [{ ...person, id: 'female_1' }, { id: 'male_1', role: 'MALE', kimonoId: 'm3', beltId: null }]
    const query = selectionQuery(couple, people); query.set('viewScene.female_1', 'scene-shrine'); query.set('viewScene.male_1', 'scene-sakura')
    const returned = returnThroughMemberPages(query)
    expect(selectionFromQuery(couple, returned)).toEqual(people)
    expect(tryOnReturnScenes(returned, people)).toEqual({ female_1: 'scene-shrine', male_1: 'scene-sakura' })
  })
  it('rejects a session from another outfit, participant or plan', () => {
    const query = new URLSearchParams({ 'viewSession.guest_1': 'viewed' })
    for (const patch of [{ kimonoId: 'other' }, { beltId: null }, { participantId: 'someone-else' }, { planId: 'other-plan' }]) {
      expect(tryOnReturnSession(query, [{ ...job('wrong', 'viewed', 'TRY_ON'), ...patch }], single.id, person)).toBeUndefined()
    }
  })
  it('keeps first entry empty and excludes photo/consent/checkout fields', () => {
    expect(tryOnReturnPath(null)).toBe('/try-on')
    const returned = new URL(tryOnReturnPath('plan=plan-outdoor&photoId=private&consent=true&hold=hold&returnTo=https://evil.test'), 'https://example.test')
    expect([...returned.searchParams.keys()]).toEqual(['plan'])
  })
})
