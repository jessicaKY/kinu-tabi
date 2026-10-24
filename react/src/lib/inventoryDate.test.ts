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
 it.each([['CONFIRMED','已預約'],['CHECKED_IN','已預約'],['REDEEMED','已預約'],['RENTED','借出中'],['RETURNED','已歸還'],['COMPLETED','已歸還']])('displays %s as %s',(status,label)=>{
  expect(inventoryBookingState({reservations:[{bookingNo:'KB1',bookingStatus:status}],allocations:[],rentals:[]},'KB1',day)).toBe(label)
 })
 it('uses selected-day allocation state',()=>{
  const row={reservations:[],allocations:[{bookingNo:'KB1',date:day,status:'RETURNED',released:false}],rentals:[]}
  expect(inventoryBookingState(row,'KB1',day)).toBe('已歸還')
 })
})
