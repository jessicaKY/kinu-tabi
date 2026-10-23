import type { Participant } from './domain'

export type SavedLook = {
  id: string; lookId: string; planId: string; name: string; planName: string
  price: number | null; total: number | null; savedPrice: number; priceChanged: boolean
  available: boolean; issues: string[]; details: string[]; createdAt: string
  participants: (Participant & { kimonoName: string; beltName: string })[]
  images: { url: string; label: string; kind: 'CATALOG' | 'GENERATED'; participantId?: string }[]
  generations: { participantId: string; generationId: string; status: string }[]
}

export function savedLookParticipants(look: SavedLook): Participant[] {
  if (!look.available) throw new Error('收藏中的方案或商品已變更，請重新選擇搭配。')
  // Generated images may expire independently; never transfer stale private references.
  return look.participants.map(p => ({ id: p.id, role: p.role, kimonoId: p.kimonoId, beltId: p.role === 'FEMALE' ? p.beltId ?? null : null }))
}

export const savedLookBookingPath = (look: SavedLook) => '/booking?' + new URLSearchParams({ plan: look.planId, lookId: look.id })

export function savedGenerationId(job: { status: string; generationId?: string; kimonoId?: string; expiresAt?: string; beltId?: string | null; referenceKind?: string } | undefined, kimonoId: string, now = Date.now(), beltId?: string | null) {
  return (beltId === undefined || ['PRESET_OUTFIT','EDITED_OUTFIT'].includes(job?.referenceKind??'') && (job?.beltId ?? null) === beltId) && job?.status === 'SUCCEEDED' && job.kimonoId === kimonoId && job.expiresAt && Date.parse(job.expiresAt) > now ? job.generationId : undefined
}

// Follow participant order, never the API's image insertion order.
export function savedLookImageRows(look: SavedLook, failed: ReadonlySet<string> = new Set()) {
  return look.participants.map(person => {
    const catalog = look.images.find(i => i.kind === 'CATALOG' &&
      (i.participantId ? i.participantId === person.id : i.label === person.kimonoName + '預製搭配示意'))
    const generation = look.generations.find(g => g.participantId === person.id && g.status === 'SUCCEEDED')
    const generated = generation && look.images.find(i => i.kind === 'GENERATED' &&
      (i.participantId ? i.participantId === person.id : i.url.split('?')[0].endsWith('/' + generation.generationId)))
    return {person, catalog, image: generated && !failed.has(generated.url) ? generated : catalog && !failed.has(catalog.url) ? catalog : undefined}
  })
}
