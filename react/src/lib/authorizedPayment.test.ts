import { describe,expect,it,vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { BookingTransactions } from '../components/BookingTransactions'
import { paymentLabel,isPaidBooking } from './domain'
import english from '../locales/en.json'
vi.mock('./i18n',()=>({useTranslation:()=> (value:unknown)=>value}))
describe('verified authorization presentation',()=>{
 it('reports card success while capture and settlement remain pending',()=>{
  const html=renderToStaticMarkup(createElement(BookingTransactions,{technical:true,value:{status:'CONFIRMED',paymentStatus:'AUTHORIZED',finance:{captureStatus:'AUTHORIZED',capturedAmount:0,refundedAmount:0,netCapturedAmount:0,settlementStatus:'NOT_CONNECTED'}}}))
  for(const text of ['已付款','預約已成立','待請款','NT$0','入帳狀態待確認'])expect(html).toContain(text)
  expect(html).not.toContain('已完成扣款')
 })
 it('does not turn cancellation into successful card payment',()=>expect(paymentLabel('AUTHORIZED',{status:'CANCELLED'})).toBe('已付款'))
 it('requires both authorization and the server-confirmed booking before success',()=>{
  expect(isPaidBooking({orderNo:'order',paymentStatus:'AUTHORIZED',status:'PAYMENT_PENDING'})).toBe(false)
  expect(isPaidBooking({orderNo:'order',bookingNo:'booking',paymentStatus:'AUTHORIZED',status:'CONFIRMED'})).toBe(true)
 })
 it('translates the new financial status labels',()=>{
  for(const text of ['已付款','請款進度：','已請款','待請款','已請款金額：','商家撥款：尚未接入銀行對帳資料，入帳狀態待確認。'])expect((english as Record<string,string>)[text]).toBeTruthy()
 })
})
