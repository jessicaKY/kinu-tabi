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
  it('describes an uncaptured reservation without promising a ticket', () => {
    expect(paymentExplanation('AUTHORIZED')).toBe('尚未全額付款，預約尚未成立。全額付款成功後才會成立預約並提供票券。')
  })
})
