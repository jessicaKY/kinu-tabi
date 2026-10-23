import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { redemptionCredential } from './ticketEligibility'
vi.mock('./i18n',()=>({useTranslation:()=> (value:unknown)=>value,displayLocale:()=> 'zh-TW'}))
import { TicketCode } from '../components/TicketCode'

describe('manual redemption and QR coexistence',()=>{
 it('keeps leading zeroes and uses exactly six ASCII digits',()=>{
  expect(redemptionCredential('012345','')).toEqual({redemptionCode:'012345'})
  for(const code of ['1','12345','1234567','１２３４５６','abcdef']) expect(redemptionCredential(code,'')).toBeNull()
 })
 it('keeps existing scanner payload and avoids sending both credentials',()=>{
  expect(redemptionCredential('',' KT1.booking.example ')).toEqual({qrPayload:'KT1.booking.example'})
  expect(redemptionCredential('012345','KT1.booking.example')).toEqual({redemptionCode:'012345'})
  expect(redemptionCredential('',' ')).toBeNull()
 })
 it('renders a current six-digit code including leading zero',()=>{
  const html=renderToStaticMarkup(createElement(TicketCode,{code:'012345',expiresAt:new Date(Date.now()+60000).toISOString()}))
  expect(html).toContain('012345');expect(html).toContain('6 位數核銷碼（免掃碼）')
 })
 it('hides missing malformed and expired codes',()=>{
  for(const code of [undefined,'12345','abcdef']) expect(renderToStaticMarkup(createElement(TicketCode,{code,expiresAt:new Date(Date.now()+60000).toISOString()}))).toBe('')
  expect(renderToStaticMarkup(createElement(TicketCode,{code:'012345',expiresAt:new Date(Date.now()-1).toISOString()}))).toBe('')
  expect(renderToStaticMarkup(createElement(TicketCode,{code:'012345',expiresAt:'invalid'}))).toBe('')
 })
})
