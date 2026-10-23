import { refundPresentation, type RefundRecord } from './refundPresentation'

export type GarmentRole = 'FEMALE' | 'MALE'
export type Plan = { id: string; name: string; city: string; kind: 'SINGLE' | 'COUPLE'; role: GarmentRole; price: number; image: string; description: string; kimonoId?: string; cities?: string[]; storeIds?: string[]; participantCount?: number; maxParticipants?: number; additionalGuestPrice?: number; includedServices?: string[]; includedBeltIds?: string[]; optionalBeltIds?: string[]; includedPhotographyOptionIds?: string[]; optionalPhotographyOptionIds?: string[]; isDemo?: boolean }
export type Belt = { id: string; name: string; price: number; category: 'BELT'; imageUrl?: string | null }
export type OutfitVariant = { beltId: string | null; beltName: string; imageUrl: string; sha256?: string }
export type Kimono = { id: string; name: string; gender: GarmentRole; color: string; imageUrl: string | null; outfitPreviewUrl?: string | null; outfitPreviews?: OutfitVariant[] }
export type PhotographyOption = { id: string; name: string; description: string; priceTwd: number | null; durationMinutes: number | null; photoCount: number | null; bookingMode: 'ONLINE' | 'ON_SITE_ONLY'; storeIds: string[] }
export type Participant = { id: string; role: GarmentRole; kimonoId: string; beltId: string | null; photoId?: string; generationId?: string }
export type Draft = { planId: string; city: string; storeId: string; date: string; slot: string; participants: Participant[]; photography: boolean; name: string; email: string; phone: string; acceptedPolicy: boolean; version?: number; draftId?: string }
export type Look = { id: string; planId: string; participants: Participant[]; generationId?: string }
export type Job = { kind?: 'TRY_ON'|'BELT'|'SCENE'; editReference?: {parentJobId:string;sceneId?:string}; jobId: string; kimonoId?: string; beltId?: string | null; referenceKind?: string; quotaState?: 'LEGACY'|'RESERVED'|'CHARGED'|'RELEASED'; status: string; generationId?: string; imageUrl?: string; resultUrl?: string; expiresAt?: string; message?: string }
export type Order = { orderNo: string; paymentStatus: string; bookingNo?: string | null; status?: string; paymentUrl?: string | null }

export const money = (value: number) => 'NT$' + new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 0 }).format(value)
export const planCities = (plan: Plan) => plan.cities ?? [plan.city]
export const isPaidBooking = (order: Order) => !!order.bookingNo && ['AUTHORIZED','PAID'].includes(order.paymentStatus) && order.status === 'CONFIRMED'
export const isPending = (status: string) => ['AUTHORIZED', 'PAYMENT_PENDING', 'PENDING', 'PROCESSING', 'REVIEW_REQUIRED', 'REFUND_REQUIRED'].includes(status)
export const isJobDone = (status: string) => ['SUCCEEDED', 'succeeded', 'COMPLETED'].includes(status)
export const isJobFailed = (status: string) => ['FAILED', 'failed', 'CANCELLED', 'EXPIRED', 'UNKNOWN', 'DELETED'].includes(status)

export function participantsFor(plan: Plan): Participant[] {
  return plan.kind === 'COUPLE'
    ? [{ id: 'female_1', role: 'FEMALE', kimonoId: '', beltId: null }, { id: 'male_1', role: 'MALE', kimonoId: '', beltId: null }]
    : [{ id: 'guest_1', role: plan.role, kimonoId: plan.kimonoId ?? '', beltId: null }]
}

export function validateParticipants(people: Participant[]) {
  if (people.length < 1 || people.length > 3) throw new Error('每筆預約限 1～3 名旅客。情侶方案計兩名。')
  if (new Set(people.map(p => p.id)).size !== people.length) throw new Error('旅客識別不可重複。')
  for (const person of people) {
    if (person.role !== 'FEMALE' && person.role !== 'MALE') throw new Error('請選擇有效的和服角色。')
    if (person.role === 'MALE' && person.beltId) throw new Error('男生無可選配件，不能加入腰帶。')
  }
  return people
}

export function updateParticipant(people: Participant[], id: string, patch: Partial<Participant>): Participant[] {
  return people.map(person => {
    if (person.id !== id) return person
    const next = { ...person, ...patch }
    if (next.role === 'MALE') next.beltId = null
    return next
  })
}

export function estimatePrice(plan: Plan, people: Participant[], belts: Belt[], photography: boolean, photographyPrice = 0) {
  validateParticipants(people)
  // A couple package's base price is charged once, never once per participant.
  const beltsTotal = people.reduce((sum, p) => sum + (p.role === 'FEMALE' && !plan.includedBeltIds?.includes(p.beltId ?? '') ? belts.find(b => b.id === p.beltId)?.price ?? 0 : 0), 0)
  const includedPeople = plan.participantCount ?? (plan.kind === 'COUPLE' ? 2 : 1)
  const extraPeople = Math.max(0, people.length - includedPeople)
  return plan.price + extraPeople * (plan.additionalGuestPrice ?? plan.price) + beltsTotal + (photography && !plan.includedPhotographyOptionIds?.includes('photo-outdoor') ? photographyPrice : 0)
}

export function secondsLeft(expiresAt: string, serverTime: string, receivedAt: number, now: number) {
  const offset = new Date(serverTime).getTime() - receivedAt
  return Math.max(0, Math.ceil((new Date(expiresAt).getTime() - (now + offset)) / 1000))
}

export const safeReturnTo = (value: string | null) => value && value.startsWith('/') && !value.startsWith('//') && !value.includes('\\') ? value : '/account'
export function localDate() {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
}

export const paymentLabel = (status?: string, transaction?:{status?:string;paymentStatus?:string;refunds?:RefundRecord[];finance?:{capturedAmount:number|null}}) => {
  if(status==='AUTHORIZED'&&transaction?.status==='CANCELLED') return '尚未扣款'
  if (['REFUNDED','PARTIALLY_REFUNDED'].includes(status??'') && transaction?.refunds?.length) {
    const labels=transaction.refunds.map(r=>refundPresentation(r,transaction.finance?.capturedAmount).label)
    if(labels.some(label=>label==='款項處理中')) return '款項處理中'
    if(labels.every(label=>label==='已取消未扣款')) return '已取消未扣款'
  }
  return status === 'REFUNDED' || status === 'PARTIALLY_REFUNDED' ? '退款完成' : status === 'VOIDED' ? '已取消未扣款' : status === 'AUTHORIZED' ? '刷卡成功' : status === 'PAID' ? '刷卡成功' : status === 'PAYMENT_PENDING' ? '付款處理中' : status === 'FAILED' ? '付款失敗' : status === 'REVIEW_REQUIRED' ? '付款處理中' : status === 'REFUND_REQUIRED' ? '款項處理中' : status ?? ''

}

export const paymentExplanation = (status?: string, transaction?:{status?:string}) => status==='AUTHORIZED'&&transaction?.status==='CANCELLED'
  ? '預約已取消，目前未扣款；交易取消狀態仍待確認。'
  : status === 'AUTHORIZED'
  ? '銀行授權已確認，預約已成立，可使用票券；請款與撥款進度另行追蹤。'
  : status === 'PAID' ? '銀行請款已完成；商家撥款入帳另行追蹤。'
  : ['PAYMENT_PENDING', 'REVIEW_REQUIRED'].includes(status ?? '') ? '付款仍在處理，請勿重複付款。' : ''
