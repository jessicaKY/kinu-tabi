import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import english from '../locales/en.json'
import { refundPresentation } from './refundPresentation'
import { paymentLabel, paymentExplanation } from './domain'
vi.mock('./i18n',()=>({useTranslation:()=> (value:unknown)=>value}))
import { BookingTransactions } from '../components/BookingTransactions'

describe('member refund presentation',()=>{
  it('uses one completed label for partial and full refunds',()=>{
    expect(paymentLabel('PARTIALLY_REFUNDED')).toBe('退款完成')
    expect(paymentLabel('REFUNDED')).toBe('退款完成')
    for(const amount of [2000,10000]) {
      const html=renderToStaticMarkup(createElement(BookingTransactions,{value:{total:10000,paymentStatus:amount===2000?'PARTIALLY_REFUNDED':'REFUNDED',finance:{capturedAmount:10000,refundedAmount:amount,netCapturedAmount:10000-amount,settlementStatus:'NOT_CONNECTED'},refunds:[{id:'example',amount,currency:'TWD',status:'SUCCEEDED',is_captured:true}],cancellations:[{kind:'MEMBER',reason:'依取消政策',amount}]}}))
      expect(html).toContain('退款完成');expect(html).toContain('原付款金額：');expect(html).toContain(amount.toLocaleString('en-US'));expect(html).toContain('依取消政策');expect(html).not.toContain('已全額退款');expect(html).not.toContain('已部分退款')
    }
  })
  it('never marks requested, processing, failed or unknown refunds complete',()=>{
    for(const status of ['REQUESTED','PROCESSING','REVIEW_REQUIRED','FAILED','UNRECOGNIZED']) expect(refundPresentation({status,is_captured:true}).label).not.toBe('退款完成')
    expect(refundPresentation({status:'PROCESSING',is_captured:true}).label).toBe('退款處理中')
  })
  it('uses actual snake-case API capture flag to distinguish a void',()=>{
    const display=refundPresentation({status:'SUCCEEDED',is_captured:false},0)
    expect(display.label).toBe('已取消未扣款');expect(display.amountLabel).toBe('取消金額：')
    expect(paymentLabel('REFUNDED',{refunds:[{status:'SUCCEEDED',is_captured:false}]})).toBe('已取消未扣款')
    const html=renderToStaticMarkup(createElement(BookingTransactions,{value:{total:10000,paymentStatus:'VOIDED',finance:{capturedAmount:0,refundedAmount:0,netCapturedAmount:0,settlementStatus:'NOT_CONNECTED'},refunds:[{id:'example',amount:10000,currency:'TWD',status:'SUCCEEDED',is_captured:false}]}}))
    expect(html).not.toContain('退款完成');expect(html).not.toContain('原付款金額：')
  })
  it('does not claim a refund or cancellation completed when capture is unknown',()=>{
    expect(refundPresentation({status:'SUCCEEDED',is_captured:null}).label).toBe('款項處理中')
    const html=renderToStaticMarkup(createElement(BookingTransactions,{value:{total:10000,paymentStatus:'REFUNDED',refunds:[{id:'example',amount:10000,currency:'TWD',status:'SUCCEEDED',is_captured:null}]}}))
    expect(html).not.toContain('退款完成');expect(html).toContain('款項處理中')
    expect(refundPresentation({status:'SUCCEEDED'},10000).label).toBe('退款完成')
  })
  it('keeps all known payment labels short and translated',()=>{
    const dictionary=english as Record<string,string>
    for(const status of ['AUTHORIZED','PAID','PAYMENT_PENDING','FAILED','REVIEW_REQUIRED','REFUND_REQUIRED','VOIDED','PARTIALLY_REFUNDED','REFUNDED']) {const label=paymentLabel(status);expect(label).not.toMatch(/確認|授權|請款/);expect(label.length).toBeLessThanOrEqual(12);expect(dictionary[label]).toBeTruthy()}
  })
  it('keeps refund labels short and translated',()=>{
    const dictionary=english as Record<string,string>
    for(const captured of [true,false,null]) for(const status of ['REQUESTED','PROCESSING','REVIEW_REQUIRED','FAILED','SUCCEEDED']) {
      const d=refundPresentation({status,is_captured:captured})
      expect(d.label.length).toBeLessThanOrEqual(6)
      for(const key of [d.label,d.amountLabel,d.notice]) expect(dictionary[key]).toBeTruthy()
    }
  })
})

describe('plain payment language',()=>{
  it('distinguishes successful booking, completed payment and failure without banking jargon',()=>{
    expect(paymentLabel('AUTHORIZED')).toBe('預約成功，尚未扣款')
    expect(paymentLabel('PAYMENT_PENDING')).toBe('付款處理中')
    expect(paymentLabel('PAID')).toBe('付款成功')
    for(const status of ['AUTHORIZED','PAYMENT_PENDING','PAID','REVIEW_REQUIRED']){
      const copy=paymentExplanation(status)
      expect(copy).not.toMatch(/確認|授權|請款/)
      expect((english as Record<string,string>)[copy]).toBeTruthy()
      const html=renderToStaticMarkup(createElement(BookingTransactions,{value:{paymentStatus:status}}))
      expect(html).toContain(copy)
    }
    expect(paymentExplanation('AUTHORIZED')).toContain('尚未完成扣款')
    expect(paymentExplanation('FAILED')).toBe('')
  })
})
