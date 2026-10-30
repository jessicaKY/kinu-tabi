import { describe,expect,it,vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { BookingTransactions } from '../components/BookingTransactions'
import { paymentLabel,isPaidBooking } from './domain'
import english from '../locales/en.json'
vi.mock('./i18n',()=>({useTranslation:()=> (value:unknown)=>value}))
describe('verified authorization presentation',()=>{
 it('reports authorization separately from capture in the approved summary',()=>{
  const html=renderToStaticMarkup(createElement(BookingTransactions,{technical:true,value:{status:'CONFIRMED',paymentStatus:'AUTHORIZED',finance:{captureStatus:'AUTHORIZED',capturedAmount:0,refundedAmount:0,netCapturedAmount:0,settlementStatus:'NOT_CONNECTED'}}}))
  for(const text of ['已授權，尚未請款','預約已成立','尚未請款'])expect(html).toContain(text)
  expect(html).not.toContain('已完成扣款')
  expect(html).not.toContain('付款狀態：已付款')
  expect(html).not.toContain('入帳狀態待確認')
 })
 it('does not turn cancellation into successful card payment',()=>expect(paymentLabel('AUTHORIZED',{status:'CANCELLED'})).toBe('已授權，尚未請款'))
 it('requires both authorization and the server-confirmed booking before success',()=>{
  expect(isPaidBooking({orderNo:'order',paymentStatus:'AUTHORIZED',status:'PAYMENT_PENDING'})).toBe(false)
  expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'AUTHORIZED',status:'CONFIRMED'})).toBe(true)
 })
 it('translates the new financial status labels',()=>{
  for(const text of ['已付款','請款進度：','已請款','待請款','已請款金額：','商家撥款：尚未接入銀行對帳資料，入帳狀態待確認。'])expect((english as Record<string,string>)[text]).toBeTruthy()
 })
})
