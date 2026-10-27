import { describe, expect, it } from 'vitest'
import { isPaidBooking, isPending, paymentLabel, paymentExplanation } from './domain'
import { bookingStatus } from '../components/BookingTransactions'
describe('verified authorization confirms reservation', () => {
  it('requires a confirmed booking and verified card authorization or capture', () => {
    for(const status of ['PAYMENT_PENDING','REVIEW_REQUIRED','SUCCEEDED','CONFIRMED','FAILED']) expect(isPaidBooking({orderNo:'order',bookingNo:'booking',status:'CONFIRMED',paymentStatus:status})).toBe(false)
    expect(isPaidBooking({orderNo:'order',paymentStatus:'PAID',status:'CONFIRMED'})).toBe(false)
    expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'PAID',status:'CANCELLED'})).toBe(false)
    expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'PAID',status:'CONFIRMED'})).toBe(true)
    expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'AUTHORIZED',status:'CONFIRMED'})).toBe(true)
  })
  it('keeps capture polling while reporting a confirmed authorization', () => {
    expect(isPending('AUTHORIZED')).toBe(true)
    expect(paymentLabel('AUTHORIZED')).toBe('已授權，尚未請款')
    expect(paymentExplanation('AUTHORIZED',{status:'CONFIRMED'})).toContain('預約已成立')
    expect(paymentExplanation('AUTHORIZED',{status:'CONFIRMED'})).not.toContain('預約資料已保留')
    expect(bookingStatus('PAYMENT_PENDING')).toBe('尚未成立預約')
  })
})
