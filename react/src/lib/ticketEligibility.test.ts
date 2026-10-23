import { describe, expect, it } from 'vitest'
import { canUseTicket } from './ticketEligibility'
import { paymentExplanation } from './domain'

describe('verified payment ticket eligibility', () => {
  it('fails closed on legacy or unpaid responses, including direct ticket links', () => {
    for (const booking of [undefined, null, {}, {status:'CONFIRMED'}, {status:'CHECKED_IN',ticketEligible:false}]) expect(canUseTicket(booking)).toBe(false)
  })
  it('requires both server eligibility and a usable booking state', () => {
    for (const status of ['CONFIRMED','CHECKED_IN']) expect(canUseTicket({status,ticketEligible:true})).toBe(true)
    for (const status of ['CANCELLED','REDEEMED','NO_SHOW','RENTED','COMPLETED','UNKNOWN']) expect(canUseTicket({status,ticketEligible:true})).toBe(false)
  })
  it('describes a verified authorization as immediately usable', () => {
    expect(paymentExplanation('AUTHORIZED')).toBe('銀行授權已確認，預約已成立，可使用票券；請款與撥款進度另行追蹤。')
  })
})
