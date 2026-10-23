import { validateParticipants, type Draft } from './domain'

// Only a successful, owned draft response can enter review; policies stay unchecked.
export function restoreMcpDraft(value: Draft, draftId: string, planId: string): Draft {
  if (value.planId !== planId) throw new Error('草稿與所選方案不符，請使用原草稿連結。')
  validateParticipants(value.participants)
  if (!value.storeId || !value.date || !value.slot || !value.name || !value.email || !value.phone || value.participants.some(p => !p.id || !p.kimonoId)) {
    throw new Error('草稿資料不完整，請重新確認預約資料。')
  }
  return { ...value, draftId, acceptedPolicy: false }
}
