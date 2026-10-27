import {describe,it,expect} from 'vitest'
import {bookingStatus} from './bookingStates'
import {paymentLabel} from './domain'
import {canUseTicket} from './ticketEligibility'
describe('five reservation and three money states',()=>{
 it('keeps physical rental progress within redeemed and unattended reservations expired',()=>{
  expect(new Set(['CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','COMPLETED','CANCELLED','NO_SHOW'].map(s=>bookingStatus(s)))).toEqual(new Set(['預約成立','已報到','已核銷','已取消','已逾期']))
 })
 it('reflects the server deadline even when a browser remains open past midnight',()=>{
  const context={ticketValidUntil:'2000-01-01T00:00:00Z',ticketEligible:true,status:'CHECKED_IN'}
  expect(bookingStatus(context.status,context)).toBe('已到場、未完成服務');expect(canUseTicket(context)).toBe(false)
 })
 it('keeps partial refunds separate from an active booking and its shared QR/code eligibility',()=>{
  const booking={status:'CHECKED_IN',ticketEligible:true,refunds:[{status:'SUCCEEDED',is_captured:false}]}
  expect(bookingStatus(booking.status)).toBe('已報到');expect(paymentLabel('PARTIALLY_REFUNDED',booking)).toBe('部分授權已取消');expect(canUseTicket(booking)).toBe(true)
  expect(paymentLabel('PAID',{refunds:[{status:'PROCESSING'}]})).toBe('退款處理中')
 })
 it('never restores a cancelled or used ticket regardless of refund success or failure',()=>{
  for(const status of ['CANCELLED','REDEEMED','RENTED','RETURNED','COMPLETED','NO_SHOW'])expect(canUseTicket({status,ticketEligible:true})).toBe(false)
  expect(paymentLabel('AUTHORIZED',{status:'CANCELLED',refunds:[]})).toBe('已授權，尚未請款')
  expect(paymentLabel('PAID',{refunds:[{status:'FAILED'}]})).toBe('退款失敗')
 })
})

it('shows distinct unserved, pending handover and overdue rental states',()=>{
 expect(bookingStatus('SERVICE_ENDED')).toBe('已到場、未完成服務（已結案）')
 expect(bookingStatus('HANDOVER_REVIEW')).toBe('待出借・跨日待確認')
 expect(bookingStatus('OVERDUE')).toBe('逾期未歸還')
 expect(bookingStatus('PARTIALLY_RETURNED')).toBe('部分歸還')
})
