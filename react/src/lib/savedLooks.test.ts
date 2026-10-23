import { describe, it, expect } from 'vitest'
import { savedGenerationId } from './savedLooks'
describe('edited result selection',()=>{
 const job={status:'SUCCEEDED',generationId:'result',kimonoId:'f1',beltId:'gold',referenceKind:'EDITED_OUTFIT',expiresAt:'2027-01-01T00:00:00Z'}
 it('retains matching edit for booking and collection',()=>expect(savedGenerationId(job,'f1',0,'gold')).toBe('result'))
 it('rejects changed belt, kimono and expired result',()=>{
  expect(savedGenerationId(job,'f1',0,'purple')).toBeUndefined()
  expect(savedGenerationId(job,'f2',0,'gold')).toBeUndefined()
  expect(savedGenerationId(job,'f1',Date.parse('2028-01-01'),'gold')).toBeUndefined()
 })
})
