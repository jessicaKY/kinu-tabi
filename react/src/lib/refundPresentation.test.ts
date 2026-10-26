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
  expect(paymentLabel(voided.paymentStatus,voided)).toBe('授權已取消')
  const html=renderToStaticMarkup(createElement(BookingTransactions,{value:voided,technical:true}))
  expect(html).toContain('取消授權金額：');expect(html).toContain('已取消授權');expect(html).not.toContain('待請款');expect(html).not.toContain('退款金額：')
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
  expect(paymentLabel('AUTHORIZED',{status:'CANCELLED',refunds:[]})).toBe('付款已授權')
  expect(paymentExplanation('AUTHORIZED',{status:'CANCELLED'})).toBe('')
  expect(financePresentation({...voided,paymentStatus:'AUTHORIZED',refunds:[]}).captureLabel).toBe('尚未請款')
 })
 it('only says a reservation exists when its booking status confirms it',()=>{
  expect(paymentLabel('AUTHORIZED')).toBe('付款已授權')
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

describe('concise financial summary requested by user',()=>{
 const paid={...voided,status:'CONFIRMED',paymentStatus:'PAID',total:15300,finance:{...finance,captureStatus:'CAPTURED',capturedAmount:15300},refunds:[]}
 it('shows only charged money for paid or redeemed bookings without refunds',()=>{
  for(const status of ['CONFIRMED','REDEEMED','COMPLETED'])expect(financeSummaryItems({...paid,status})).toEqual([{label:'已扣款',amount:15300}])
  const html=renderToStaticMarkup(createElement(FinanceSummary,{value:paid}))
  for(const absent of ['待查核','淨請款','商家收款','已退款'])expect(html).not.toContain(absent)
 })
 it('shows charged and refunded amounts for partial and full refunds',()=>{
  for(const amount of [3000,15300])expect(financeSummaryItems({...paid,status:'REDEEMED',paymentStatus:amount===15300?'REFUNDED':'PARTIALLY_REFUNDED',refunds:[{...voided.refunds![0],is_captured:true,amount}]})).toEqual([{label:'已扣款',amount:15300},{label:'已退款',amount}])
 })
 it('shows zero only for confirmed zero-charge failure and keeps uncertainty explicit',()=>{
  expect(financeSummaryItems({...paid,paymentStatus:'FAILED',finance})).toEqual([{label:'已扣款',amount:0}])
  expect(financeSummaryItems({...paid,paymentStatus:'REVIEW_REQUIRED',finance:undefined})).toEqual([{label:'付款結果確認中'}])
 })
 it('does not describe authorization or redemption as a charge',()=>{
  expect(financeSummaryItems({...paid,status:'REDEEMED',paymentStatus:'AUTHORIZED',finance})).toEqual([{label:'已授權',amount:15300},{label:'尚未扣款'}])
  expect(financeSummaryItems(voided)).toEqual([{label:'已扣款',amount:0},{label:'授權已取消'}])
 })
 it('shows only an existing refund attempt as processing, failed or unknown',()=>{
  for(const [status,label] of [['PROCESSING','退款處理中'],['FAILED','退款失敗'],['REVIEW_REQUIRED','退款結果確認中']])expect(financeSummaryItems({...paid,refunds:[{...voided.refunds![0],status,is_captured:true}]})).toEqual([{label:'已扣款',amount:15300},{label}])
 })
})

describe('payment status follows the latest summary categories',()=>{
 it.each([
  ['PAID','已付款'],['PARTIALLY_REFUNDED','部分退款'],['REFUNDED','已退款'],
  ['FAILED','付款失敗'],['AUTHORIZED','付款已授權'],['VOIDED','授權已取消'],
  ['REFUND_REQUIRED','退款處理中'],['PAYMENT_PENDING','付款結果確認中'],['REVIEW_REQUIRED','付款結果確認中']
 ])('%s uses %s for existing and new bookings',(status,label)=>{
  expect(paymentLabel(status)).toBe(label)
  expect(paymentLabel(status,{status:'REDEEMED',refunds:[]})).toBe(label)
 })
})
