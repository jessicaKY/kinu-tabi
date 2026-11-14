import { describe, expect, it } from 'vitest'
import { needsReturnedPreparation, type PreparationUnit } from './returnedPreparation'

const returnedAt = '2026-11-15T01:00:00+09:00'
const later = '2026-11-15T02:00:00+09:00'
function unit(overrides: Partial<PreparationUnit> = {}): PreparationUnit {
  return { inventoryId: 'item-001', name: '和服', status: 'CLEANING',
    rentals: [{ id: 'rental-1', returned_at: returnedAt }], audits: [], ...overrides }
}
describe('durable preparation eligibility', () => {
  it('recovers pending cleaning and repair from server records on a fresh page', () => {
    expect(needsReturnedPreparation(unit(), 'rental-1')).toBe(true)
    expect(needsReturnedPreparation(unit({status:'MAINTENANCE'}), 'rental-1')).toBe(true)
  })
  it('excludes outstanding, inactive and available items', () => {
    for (const status of ['RENTED','INACTIVE','AVAILABLE']) expect(needsReturnedPreparation(unit({status}), 'rental-1')).toBe(false)
    expect(needsReturnedPreparation(unit({rentals:[{id:'rental-1',returned_at:null}]}), 'rental-1')).toBe(false)
  })
  it('never reopens a completed older rental when an item is rented and returned again', () => {
    expect(needsReturnedPreparation(unit({rentals:[{id:'rental-2',returned_at:later},{id:'rental-1',returned_at:returnedAt}]}), 'rental-1')).toBe(false)
  })
  it('does not reopen completed or lost items sent to maintenance later', () => {
    for (const status of ['AVAILABLE','INACTIVE']) {
      expect(needsReturnedPreparation(unit({audits:[{action:'INVENTORY_STATE',created_at:later,details:{new:status}}]}), 'rental-1')).toBe(false)
    }
  })
  it('allows cleaning-to-maintenance and ignores earlier preparation history', () => {
    expect(needsReturnedPreparation(unit({status:'MAINTENANCE',audits:[
      {action:'INVENTORY_STATE',created_at:later,details:{new:'MAINTENANCE'}},
      {action:'INVENTORY_STATE',created_at:'2026-11-14T02:00:00+09:00',details:{new:'AVAILABLE'}},
    ]}), 'rental-1')).toBe(true)
  })
  it('does not enable preparation when authoritative history is missing', () => {
    expect(needsReturnedPreparation(unit({audits:undefined}), 'rental-1')).toBe(false)
    expect(needsReturnedPreparation(unit({rentals:undefined}), 'rental-1')).toBe(false)
    expect(needsReturnedPreparation(unit(), '')).toBe(false)
  })
})
