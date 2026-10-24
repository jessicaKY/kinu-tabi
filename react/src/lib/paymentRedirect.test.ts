import { describe, expect, it } from 'vitest'
import { tappayPaymentUrl } from './paymentRedirect'
describe('TapPay redirect', () => {
  it('accepts HTTPS provider payment URLs', () => {
    const value='https://sandbox-redirect.tappaysdk.com/redirect?transaction=fixture'
    expect(tappayPaymentUrl(value)).toBe(value)
  })
  it('rejects browser-injected or lookalike targets', () => {
    for(const value of [null,undefined,'javascript:alert(1)','http://sandbox-redirect.tappaysdk.com/','https://tappaysdk.com.evil.invalid/','https://evil.invalid/','https://user@tappaysdk.com/','https://tappaysdk.com:444/','https://tappaysdk.com\\@evil.invalid/','https://tappaysdk.com/\n']) expect(tappayPaymentUrl(value)).toBeNull()
  })
})

import { beginPaymentRedirect, type PaymentRedirectPhase } from './paymentRedirect'
describe('automatic verification and interruption recovery', () => {
  const order={orderNo:'original-order',paymentStatus:'PAYMENT_PENDING',paymentUrl:'https://sandbox-redirect.tappaysdk.com/original-transaction'}
  function fixture(attempted=false) {
    const phases:PaymentRedirectPhase[]=[];const destinations:string[]=[];let timeout:()=>void=()=>{};let cancelled=false
    const runtime={attempted:()=>attempted,recordAttempt:()=>{attempted=true},navigate:(url:string)=>{destinations.push(url)},schedule:(fn:()=>void)=>{timeout=fn;return()=>{cancelled=true}}}
    return {runtime,phases,destinations,update:(phase:PaymentRedirectPhase)=>phases.push(phase),interrupt:()=>{if(!cancelled)timeout()}}
  }
  it('automatically navigates without exposing a continuation button first', () => {
    const f=fixture();beginPaymentRedirect(order,false,false,f.runtime,f.update)
    expect(f.destinations).toEqual([order.paymentUrl]);expect(f.phases).toEqual(['redirecting'])
    f.interrupt();expect(f.phases).toEqual(['redirecting','interrupted'])
  })
  it('does not auto-loop on reload; manual continuation uses the same transaction', () => {
    const f=fixture(true);beginPaymentRedirect(order,false,false,f.runtime,f.update)
    expect(f.phases).toEqual(['interrupted']);expect(f.destinations).toEqual([])
    beginPaymentRedirect(order,false,true,f.runtime,f.update)
    expect(f.destinations).toEqual([order.paymentUrl])
  })
  it('checks backend state on provider return and never sends the customer back', () => {
    const f=fixture(true);beginPaymentRedirect(order,true,false,f.runtime,f.update)
    expect(f.phases).toEqual(['checking']);expect(f.destinations).toEqual([])
  })
  it('never redirects authorized, paid, failed, or cancelled transactions', () => {
    for(const status of ['AUTHORIZED','PAID','FAILED','REVIEW_REQUIRED','VOIDED']){
      const f=fixture();beginPaymentRedirect({...order,paymentStatus:status},false,false,f.runtime,f.update)
      expect(f.phases).toEqual(['checking']);expect(f.destinations).toEqual([])
    }
  })
  it('rejects invalid destinations and cancels timers on unmount', () => {
    const f=fixture();beginPaymentRedirect({...order,paymentUrl:'https://evil.invalid'},false,false,f.runtime,f.update)
    expect(f.destinations).toEqual([])
    const g=fixture();const cancel=beginPaymentRedirect(order,false,false,g.runtime,g.update);cancel();g.interrupt()
    expect(g.phases).toEqual(['redirecting'])
  })
})
