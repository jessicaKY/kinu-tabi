import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import english from '../locales/en.json'
import { paymentLabel, paymentExplanation } from './domain'
import { BookingTransactions, type TransactionSummary } from '../components/BookingTransactions'
vi.mock('./i18n',()=>({useTranslation:()=> (value:unknown)=>value}))

const cancelled:TransactionSummary={status:'CANCELLED',paymentStatus:'AUTHORIZED',finance:{capturedAmount:0,refundedAmount:0,netCapturedAmount:0,settlementStatus:'NOT_CONNECTED'},cancellations:[{kind:'MEMBER',reason:'會員取消預約',amount:0}]}
const render=(value:TransactionSummary)=>renderToStaticMarkup(createElement(BookingTransactions,{value}))
describe('cancelled booking copy',()=>{
  it('does not claim the cancelled booking is successful or retained',()=>{
    expect(paymentLabel('AUTHORIZED',cancelled)).toBe('已授權，尚未請款')
    const html=render(cancelled)
    expect(html).not.toContain('預約已成立')
    expect(html).not.toMatch(/預約成功|預約資料已保留|已取消未扣款/)
  })
  it('shows the requested cancellation wording without a nonexistent refund',()=>{
    const html=render(cancelled)
    expect(html).toContain('已取消預約')
    expect(html).not.toMatch(/會員取消：|會員取消預約/)
  })
  it('preserves a custom cancellation reason',()=>{
    expect(render({...cancelled,cancellations:[{kind:'MEMBER',reason:'行程變更',amount:0}]})).toContain('行程變更')
  })
  it('keeps completed transaction cancellation distinct from an unconfirmed one',()=>{
    expect(paymentLabel('REFUNDED',{...cancelled,refunds:[{status:'SUCCEEDED',is_captured:false}]})).toBe('授權已取消（未扣款）')
    expect(paymentExplanation('VOIDED',cancelled)).toBe('')
  })
  it('provides English for all new cancellation copy',()=>{
    const dictionary=english as Record<string,string>
    for(const text of ['取消預約','已取消預約',paymentLabel('AUTHORIZED',cancelled),paymentExplanation('AUTHORIZED',cancelled)].filter(Boolean)) expect(dictionary[text]).toBeTruthy()
  })
})
