import { describe, expect, it } from 'vitest'
import { isPaidBooking, isPending, paymentLabel, paymentExplanation } from './domain'
import { bookingStatus } from '../components/BookingTransactions'
describe('full payment before reservation success', () => {
  it('requires a confirmed booking and a verified PAID state', () => {
    for(const status of ['AUTHORIZED','PAYMENT_PENDING','REVIEW_REQUIRED','SUCCEEDED','CONFIRMED','FAILED']) expect(isPaidBooking({orderNo:'order',bookingNo:'booking',status:'CONFIRMED',paymentStatus:status})).toBe(false)
    expect(isPaidBooking({orderNo:'order',paymentStatus:'PAID',status:'CONFIRMED'})).toBe(false)
    expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'PAID',status:'CANCELLED'})).toBe(false)
    expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'PAID',status:'CONFIRMED'})).toBe(true)
  })
  it('keeps polling authorization and never describes it as successful booking', () => {
    expect(isPending('AUTHORIZED')).toBe(true)
    expect(paymentLabel('AUTHORIZED')).toBe('付款處理中')
    expect(paymentExplanation('AUTHORIZED')).toContain('預約尚未成立')
    expect(paymentExplanation('AUTHORIZED')).not.toContain('預約資料已保留')
    expect(bookingStatus('PAYMENT_PENDING')).toBe('付款處理中')
  })
})
