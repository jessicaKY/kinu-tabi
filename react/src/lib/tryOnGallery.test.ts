import { describe, expect, it } from 'vitest'
import { tryOnGallery } from './tryOnGallery'
import type { Job, Participant } from './domain'

const person: Participant = { id: 'female_1', role: 'FEMALE', kimonoId: 'f2', beltId: 'blue' }
const job = (jobId: string, kind: Job['kind'], sceneId?: string): Job => ({
  jobId, kind, sessionId: 'current', participantId: 'female_1', planId: 'plan-couple',
  kimonoId: 'f2', beltId: 'blue', status: 'SUCCEEDED', imageUrl: `/images/${jobId}`,
  ...(sceneId ? { editReference: { parentJobId: 'base', sceneId } } : {}),
})

describe('try-on result gallery', () => {
  it('keeps both completed scenes and the base image without creating another job', () => {
    const gallery = tryOnGallery([job('temple', 'SCENE', 'scene-shrine'), job('cherry', 'SCENE', 'scene-sakura'), job('base', 'TRY_ON')], undefined, 'plan-couple', person)
    expect(gallery.base?.jobId).toBe('base')
    expect(gallery.scenes.get('scene-sakura')?.jobId).toBe('cherry')
    expect(gallery.scenes.get('scene-shrine')?.jobId).toBe('temple')
  })
  it('does not mix an old session into a fresh upload or another outfit', () => {
    const old = job('old-scene', 'SCENE', 'scene-sakura')
    old.sessionId = 'old'
    const unrelated = job('different-belt', 'TRY_ON')
    unrelated.beltId = 'pink'
    const gallery = tryOnGallery([old, unrelated, job('base', 'TRY_ON')], undefined, 'plan-couple', person, 'current')
    expect(gallery.base?.jobId).toBe('base')
    expect(gallery.scenes.size).toBe(0)
  })
})
