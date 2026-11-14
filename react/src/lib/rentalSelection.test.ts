import { describe, it, expect } from 'vitest'
import { rentalSelection } from './rentalSelection'

describe('rental return selection', () => {
  it('does not select anything on behalf of staff', () => {
    expect(rentalSelection(['kimono', 'belt'], [])).toEqual([])
  })
  it('returns only the item staff selected for a partial return', () => {
    expect(rentalSelection(['kimono', 'belt'], ['belt'])).toEqual(['belt'])
  })
  it('allows both items after they are explicitly selected', () => {
    expect(rentalSelection(['kimono', 'belt'], ['belt', 'kimono'])).toEqual(['belt', 'kimono'])
  })
  it('drops items already returned and selections from another booking', () => {
    expect(rentalSelection(['kimono'], ['belt', 'other-booking', 'kimono'])).toEqual(['kimono'])
    expect(rentalSelection([], ['kimono'])).toEqual([])
  })
  it('never submits duplicates', () => {
    expect(rentalSelection(['belt'], ['belt', 'belt'])).toEqual(['belt'])
  })
})
