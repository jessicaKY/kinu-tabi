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
