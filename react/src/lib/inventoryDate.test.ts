import { describe, expect, it } from 'vitest'
import { inventoryForDate, reservationIds } from './inventoryDate'

const day = '2026-10-24'
const base = { status: 'AVAILABLE', availability: 'RESERVED', reservations: [], allocations: [] }
describe('inventory selected-date display', () => {
  it('excludes synthetic holds and allocations without altering source data', () => {
    const source = { ...base, reservations: [{ bookingNo: 'KBTEST20261024REDEEM01', status: 'CONFIRMED' }], allocations: [{ bookingNo: 'KBTEST20261023REDEEM01', date: day, released: false }] }
    const row = inventoryForDate(source, day)
    expect(row.availability).toBe('AVAILABLE')
    expect(reservationIds(row, day)).toEqual([])
    expect(row.allocations).toEqual([])
    expect(source.reservations).toHaveLength(1)
  })
  it('keeps other dates in history but excludes them from selected-day availability', () => {
    const row = inventoryForDate({ ...base, allocations: [{ bookingNo: 'KBREAL', date: '2026-10-31', released: false }] }, day)
    expect(row.allocations).toHaveLength(1)
    expect(row.availability).toBe('AVAILABLE')
    expect(reservationIds(row, day)).toEqual([])
    expect(inventoryForDate(row, '2026-10-31').availability).toBe('RESERVED')
    expect(reservationIds(row, '2026-10-31')).toEqual(['KBREAL'])
  })
  it('deduplicates an actual booking present in both sources', () => {
    const row = inventoryForDate({ ...base, reservations: [{ bookingNo: 'KBREAL', status: 'CONFIRMED' }], allocations: [{ bookingNo: 'KBREAL', date: day, released: false }] }, day)
    expect(reservationIds(row, day)).toEqual(['KBREAL'])
    expect(row.availability).toBe('RESERVED')
  })
  it('released records remain history and do not occupy the day', () => {
    const row = inventoryForDate({ ...base, allocations: [{ bookingNo: 'KBREAL', date: day, released: true }] }, day)
    expect(row.allocations).toHaveLength(1)
    expect(row.availability).toBe('AVAILABLE')
    expect(reservationIds(row, day)).toEqual([])
  })
  it.each(['HELD', 'PAYMENT_PENDING'])('preserves anonymous %s holds', status => {
    expect(inventoryForDate({ ...base, reservations: [{ status }] }, day).availability).toBe('RESERVED')
  })
  it.each(['CLEANING', 'MAINTENANCE', 'RENTED', 'INACTIVE'])('preserves physical %s unavailability', status => {
    expect(inventoryForDate({ ...base, status }, day).availability).toBe('UNAVAILABLE')
  })
})

import { groupInventory, inventoryBookingState } from './inventoryDate'
describe('same-style inventory',()=>{
 it('groups five copies into one style without crossing stores or kinds',()=>{
  const units=Array.from({length:5},(_,i)=>({inventoryId:`u${i}`,storeId:'tokyo',kind:'KIMONO',resourceId:'red'}))
  const result=groupInventory([...units,{...units[0],inventoryId:'kyoto',storeId:'kyoto'},{...units[0],inventoryId:'belt',kind:'BELT'}])
  expect(result.map(g=>g.units.length)).toEqual([5,1,1])
 })
 it.each([['CONFIRMED','已預約'],['CHECKED_IN','已報到、待核銷'],['REDEEMED','待出借'],['RENTED','借出中'],['RETURNED','已歸還'],['COMPLETED','已歸還']])('displays %s as %s',(status,label)=>{
  expect(inventoryBookingState({reservations:[{bookingNo:'KB1',bookingStatus:status}],allocations:[],rentals:[]},'KB1',day)).toBe(label)
 })
 it('uses selected-day allocation state',()=>{
  const row={reservations:[],allocations:[{bookingNo:'KB1',date:day,status:'RETURNED',released:false}],rentals:[]}
  expect(inventoryBookingState(row,'KB1',day)).toBe('已歸還')
 })
})


import { dailyBookingCount } from './inventoryDate'
describe('daily booking count independent of physical stock',()=>{
 const unit=(status:string,bookingStatus='CONFIRMED',released=false)=>({status,availability:'UNAVAILABLE',allocations:[{bookingNo:'KBREAL',date:day,status:bookingStatus,released}],reservations:[{bookingNo:'KBREAL',status:'CONFIRMED',bookingStatus}]})
 it('counts both kimonos and the cleaning belt once each',()=>{
  expect(dailyBookingCount([unit('AVAILABLE','RETURNED'),unit('AVAILABLE','RETURNED'),unit('CLEANING','RETURNED')],day)).toBe(3)
 })
 it.each(['CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','COMPLETED','NO_SHOW'])('keeps %s bookings after physical changes and allocation release',status=>{
  for(const physical of ['AVAILABLE','RENTED','CLEANING','MAINTENANCE'])expect(dailyBookingCount([unit(physical,status,true)],day)).toBe(1)
 })
 it('cancellation overrides stale hold data',()=>{
  const row=unit('CLEANING','CANCELLED',true);row.reservations[0].bookingStatus='CONFIRMED'
  expect(dailyBookingCount([row],day)).toBe(0)
 })
 it('does not count other dates, synthetic bookings, or pending holds',()=>{
  expect(dailyBookingCount([{allocations:[{bookingNo:'KBREAL',date:'2026-10-31',status:'CONFIRMED',released:false},{bookingNo:'KBTEST1',date:day,status:'CONFIRMED',released:false}],reservations:[{status:'HELD'},{bookingNo:'KBPENDING',status:'PAYMENT_PENDING'}]}],day)).toBe(0)
 })
 it('counts five copies without double-counting reservation and allocation',()=>{
  expect(dailyBookingCount(Array.from({length:5},()=>unit('CLEANING','RETURNED')),day)).toBe(5)
 })
 it('counts confirmed date-scoped orders awaiting allocation',()=>{
  expect(dailyBookingCount([{allocations:[],reservations:[{bookingNo:'KBREAL',status:'CONFIRMED',bookingStatus:'CONFIRMED'}]}],day)).toBe(1)
 })
})

describe('per-piece rental progress',()=>{
 const a={bookingNo:'REAL',date:day,released:false,status:'RENTED'}
 it('one returned piece is not shown as borrowed because another piece remains out',()=>{
  expect(inventoryBookingState({allocations:[a],reservations:[],rentals:[{bookingNo:'REAL',returnedAt:'2026-10-24T12:00:00Z'}]},'REAL',day)).toBe('已歸還')
  expect(inventoryBookingState({allocations:[a],reservations:[],rentals:[{bookingNo:'REAL'}]},'REAL',day)).toBe('借出中')
 })
 it('shows pending handover only after redemption',()=>{
  expect(inventoryBookingState({allocations:[{...a,status:'REDEEMED'}],reservations:[],rentals:[]},'REAL',day)).toBe('待出借')
  expect(inventoryBookingState({allocations:[{...a,status:'CHECKED_IN'}],reservations:[],rentals:[]},'REAL',day)).toBe('已報到、待核銷')
 })
})
