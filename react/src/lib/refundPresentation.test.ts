import {describe,it,expect,vi} from 'vitest'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import english from '../locales/en.json'
import {refundPresentation,financePresentation,financeSummaryItems} from './refundPresentation'
import {paymentLabel,paymentExplanation} from './domain'
vi.mock('./i18n',()=>({useTranslation:()=> (v:unknown)=>v}))
import {BookingTransactions,FinanceSummary,type TransactionSummary} from '../components/BookingTransactions'
const finance={captureStatus:'AUTHORIZED',capturedAmount:0,refundedAmount:null,netCapturedAmount:null,settlementStatus:'NOT_CONNECTED'}
const voided:TransactionSummary={total:12300,status:'CANCELLED',paymentStatus:'REFUNDED',finance,refunds:[{id:'void',status:'SUCCEEDED',amount:12300,currency:'TWD',is_captured:false}]}
describe('unified transaction wording',()=>{
 it('distinguishes a completed authorization cancellation from actual refunded funds',()=>{
  expect(paymentLabel(voided.paymentStatus,voided)).toBe('授權已取消（未扣款）')
  const html=renderToStaticMarkup(createElement(BookingTransactions,{value:voided,technical:true}))
  expect(html).toContain('取消授權金額：');expect(html).toContain('授權已取消（未扣款）');expect(html).not.toContain('待請款');expect(html).not.toContain('退款金額：')
  expect(financePresentation(voided)).toMatchObject({capturedAmount:0,refundedAmount:0,netCapturedAmount:0})
 })
 it('gives order and booking APIs identical totals from the same refund evidence',()=>{
  const order=renderToStaticMarkup(createElement(FinanceSummary,{value:voided}))
  const booking=renderToStaticMarkup(createElement(FinanceSummary,{value:{...voided,finance:{...finance,refundedAmount:0,netCapturedAmount:0}}}))
  expect(order).toBe(booking);expect(order).not.toContain('待查核')
 })
 it('counts captured refunds but does not add cancelled authorizations to actual refunds',()=>{
  const v={...voided,paymentStatus:'PARTIALLY_REFUNDED',finance:{...finance,captureStatus:'CAPTURED',capturedAmount:10000},refunds:[...voided.refunds!,{id:'refund',status:'SUCCEEDED',amount:2000,currency:'TWD',is_captured:true}]}
  expect(paymentLabel(v.paymentStatus,v)).toBe('部分退款')
  expect(financePresentation(v)).toMatchObject({refundedAmount:2000,netCapturedAmount:8000,captureLabel:'已請款'})
 })
 it('keeps a contradictory net amount unknown rather than showing a negative settlement',()=>{
  const v={...voided,refunds:[{...voided.refunds![0],is_captured:true}]}
  expect(financePresentation(v)).toMatchObject({refundedAmount:12300,netCapturedAmount:null})
 })
 it('keeps unknown capture and missing completed refund records unknown',()=>{
  const v={...voided,refunds:[{...voided.refunds![0],is_captured:null}]}
  expect(refundPresentation(v.refunds[0],0).label).toBe('款項處理已完成')
  expect(financePresentation(v).refundedAmount).toBeNull()
  expect(financePresentation({...v,refunds:[]}).refundedAmount).toBeNull()
 })
 it('does not turn failed or unverified refunds into completed refunds',()=>{
  for(const [status,label] of [['REQUESTED','退款處理中'],['PROCESSING','退款處理中'],['FAILED','退款失敗'],['REVIEW_REQUIRED','退款結果確認中'],['UNKNOWN','退款結果確認中']]){
   const r={status,is_captured:true};expect(refundPresentation(r).label).toBe(label);expect(paymentLabel('PAID',{refunds:[r]})).toBe(label)
  }
  expect(paymentLabel('REFUNDED',{refunds:[{status:'SUCCEEDED',is_captured:true},{status:'FAILED',is_captured:true}]})).toBe('退款失敗')
 })
 it('does not infer cancellation just because the booking was cancelled',()=>{
  expect(paymentLabel('AUTHORIZED',{status:'CANCELLED',refunds:[]})).toBe('已授權，尚未請款')
  expect(paymentExplanation('AUTHORIZED',{status:'CANCELLED'})).toBe('')
  expect(financePresentation({...voided,paymentStatus:'AUTHORIZED',refunds:[]}).captureLabel).toBe('尚未請款')
 })
 it('only says a reservation exists when its booking status confirms it',()=>{
  expect(paymentLabel('AUTHORIZED')).toBe('已授權，尚未請款')
  expect(paymentLabel('REVIEW_REQUIRED')).toBe('付款結果確認中')
  expect(paymentExplanation('AUTHORIZED')).not.toContain('預約已成立')
  expect(paymentExplanation('AUTHORIZED',{status:'CONFIRMED'})).toContain('預約已成立')
  expect(paymentExplanation('PAID',{status:'PAYMENT_PENDING'})).not.toContain('預約已成立')
 })
 it('uses translated labels and notices for every known outcome',()=>{
  const en=english as Record<string,string>
  for(const status of ['AUTHORIZED','PAID','PAYMENT_PENDING','REVIEW_REQUIRED','FAILED','UNPAID','VOIDED','REFUNDED','PARTIALLY_REFUNDED','REFUND_REQUIRED']){
   expect(en[paymentLabel(status)]).toBeTruthy()
   const explanation=paymentExplanation(status);if(explanation)expect(en[explanation]).toBeTruthy()
  }
  for(const flag of [true,false,null])for(const status of ['REQUESTED','PROCESSING','SUCCEEDED','FAILED','REVIEW_REQUIRED'])for(const txt of Object.values(refundPresentation({status,is_captured:flag})))expect(en[txt]).toBeTruthy()
 })
})

describe('merchant transaction amounts',()=>{
 const paid={...voided,status:'CONFIRMED',paymentStatus:'PAID',total:15300,finance:{...finance,captureStatus:'CAPTURED',capturedAmount:15300},refunds:[]}
 it('omits redundant charge totals and refund rows without refunds',()=>{
  for(const status of ['CONFIRMED','REDEEMED','COMPLETED'])expect(financeSummaryItems({...paid,status})).toEqual([])
  const html=renderToStaticMarkup(createElement(BookingTransactions,{value:paid,technical:true}))
  expect(html).toContain('訂單總額：');expect(html).toContain('付款狀態：已付款')
  for(const absent of ['待查核','淨請款','已扣款','商家撥款','請款進度','退款金額'])expect(html).not.toContain(absent)
 })
 it('shows completed actual refunds once, excluding voids',()=>{
  for(const amount of [3000,15300])expect(financeSummaryItems({...paid,paymentStatus:amount===15300?'REFUNDED':'PARTIALLY_REFUNDED',refunds:[{...voided.refunds![0],is_captured:true,amount}]})).toEqual([{label:'已退款金額：',amount}])
  expect(financeSummaryItems(voided)).toEqual([])
 })
 it('renders the approved full refund and processing cards without duplicate amount rows',()=>{
  const refund={...voided.refunds![0],is_captured:true,amount:15300}
  const full=renderToStaticMarkup(createElement(BookingTransactions,{value:{...paid,paymentStatus:'REFUNDED',refunds:[refund]}}))
  expect(full).toContain('付款狀態：已全額退款');expect(full.match(/已退款金額：/g)).toHaveLength(1);expect(full).not.toContain('原付款金額')
  const pending=renderToStaticMarkup(createElement(BookingTransactions,{value:{...paid,refunds:[{...refund,status:'PROCESSING',amount:3000}]}}))
  expect(pending).toContain('付款狀態：退款處理中');expect(pending).toContain('申請退款金額：NT$3,000');expect(pending).not.toContain('已退款金額：')
  const authorized=renderToStaticMarkup(createElement(BookingTransactions,{value:{...paid,paymentStatus:'AUTHORIZED',finance}}))
  expect(authorized).toContain('付款狀態：已授權，尚未請款');expect(authorized).not.toContain('已扣款')
 })
 it('only asserts no charge when failed payment has explicit zero-charge evidence',()=>{
  expect(paymentLabel('FAILED',{...paid,finance})).toBe('付款失敗（未扣款）')
  expect(paymentLabel('FAILED')).toBe('付款結果確認中')
  expect(paymentLabel('FAILED',paid)).toBe('付款結果確認中')
 })
 it('keeps completed and requested refund amounts separate',()=>{
  const refund={...voided.refunds![0],is_captured:true,amount:3000}
  expect(financeSummaryItems({...paid,refunds:[refund,{...refund,status:'PROCESSING',amount:2000}]})).toEqual([{label:'已退款金額：',amount:3000},{label:'申請退款金額：',amount:2000}])
  expect(financeSummaryItems({...paid,refunds:[{...refund,is_captured:null}]})).toEqual([])
 })
})

describe('payment status follows the latest summary categories',()=>{
 it.each([
  ['PAID','已付款'],['PARTIALLY_REFUNDED','部分退款'],['REFUNDED','已全額退款'],
  ['FAILED','付款結果確認中'],['AUTHORIZED','已授權，尚未請款'],['VOIDED','授權已取消（未扣款）'],
  ['REFUND_REQUIRED','退款處理中'],['PAYMENT_PENDING','付款結果確認中'],['REVIEW_REQUIRED','付款結果確認中']
 ])('%s uses %s for existing and new bookings',(status,label)=>{
  expect(paymentLabel(status)).toBe(label)
  expect(paymentLabel(status,{status:'REDEEMED',refunds:[]})).toBe(label)
 })
})
