import { describe, expect, it } from 'vitest'
import { adminBookingLabel, adminOrderGuidance, adminVisit, adminNotificationLabel } from './adminOrderPresentation'

describe('admin order presentation separates payment from service', () => {
  it('does not call a paid order without a booking confirmed', () => {
    const row = { orderNo:'KT1', status:'PAID', paymentStatus:'PAID' }
    expect(adminBookingLabel(row)).toBe('尚未成立預約')
    expect(adminOrderGuidance(row)).toContain('預約尚未成立')
  })
  it('uses booking status rather than the order payment status', () => {
    expect(adminBookingLabel({ bookingNo:'KB1', status:'PAID', bookingStatus:'CANCELLED' })).toBe('已取消')
    expect(adminBookingLabel({ bookingNo:'KB1', status:'PAID' })).toBe('預約狀態待查核')
  })
  it('explains an expired paid visit without inferring a refund', () => {
    const row = { bookingNo:'KB1', status:'NO_SHOW', paymentStatus:'PAID' }
    expect(adminBookingLabel(row)).toBe('已逾期')
    expect(adminOrderGuidance(row)).toBe('服務期限已過，請核對報到、出借與款項紀錄。')
  })
  it('surfaces incomplete refunds ahead of routine service guidance', () => {
    const row = { bookingNo:'KB1', status:'CONFIRMED', paymentStatus:'PAID', refunds:[{id:'R1',currency:'TWD',amount:100,status:'FAILED',isCaptured:true}] }
    expect(adminOrderGuidance(row)).toContain('款項處理失敗')
  })
  it('keeps partial returns visible and completed visits quiet', () => {
    expect(adminOrderGuidance({bookingNo:'KB1',fulfillmentStatus:'PARTIALLY_RETURNED'})).toContain('未歸還')
    expect(adminOrderGuidance({bookingNo:'KB1',fulfillmentStatus:'COMPLETED'})).toBe('')
  })
  it('renders a visit in Japan time and supports separate date/time fields', () => {
    expect(adminVisit({startTime:'2026-10-29T01:00:00Z'})).toBe('2026-10-29　10:00')
    expect(adminVisit({date:'2026-10-29',startTime:'10:00'})).toBe('2026-10-29　10:00')
  })
  it('does not treat missing notification evidence as no notification', () => {
    expect(adminNotificationLabel(undefined)).toBe('通知紀錄待查核')
    expect(adminNotificationLabel([])).toBe('尚無通知紀錄')
  })
})
