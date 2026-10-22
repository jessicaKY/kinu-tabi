import type { Participant } from './domain'

export type SavedLook = {
  id: string; lookId: string; planId: string; name: string; planName: string
  price: number | null; total: number | null; savedPrice: number; priceChanged: boolean
  available: boolean; issues: string[]; details: string[]; createdAt: string
  participants: (Participant & { kimonoName: string; beltName: string })[]
  images: { url: string; label: string; kind: 'CATALOG' | 'GENERATED' }[]
  generations: { participantId: string; generationId: string; status: string }[]
}

export function savedLookParticipants(look: SavedLook): Participant[] {
  if (!look.available) throw new Error('收藏中的方案或商品已變更，請重新選擇搭配。')
  // Generated images may expire independently; never transfer stale private references.
  return look.participants.map(p => ({ id: p.id, role: p.role, kimonoId: p.kimonoId, beltId: p.role === 'FEMALE' ? p.beltId ?? null : null }))
}

export const savedLookBookingPath = (look: SavedLook) => '/booking?' + new URLSearchParams({ plan: look.planId, lookId: look.id })

export function savedGenerationId(job: { status: string; generationId?: string; kimonoId?: string; expiresAt?: string } | undefined, kimonoId: string, now = Date.now()) {
  return job?.status === 'SUCCEEDED' && job.kimonoId === kimonoId && job.expiresAt && Date.parse(job.expiresAt) > now ? job.generationId : undefined
}
