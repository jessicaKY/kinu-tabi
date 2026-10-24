import { describe,it,expect } from 'vitest'
import { stockLeft,stockProblems,availableKimonos,availableBelts,stockMessage } from './bookingInventory'
import type { Participant,Kimono,Belt,Plan } from './domain'
const people:Participant[]=[{id:'f',role:'FEMALE',kimonoId:'f1',beltId:null},{id:'m',role:'MALE',kimonoId:'m1',beltId:null}]
const rows=[{kind:'KIMONO',resourceId:'f1',remainingQuantity:0},{kind:'KIMONO',resourceId:'f2',remainingQuantity:1},{kind:'KIMONO',resourceId:'m1',remainingQuantity:1},{kind:'BELT',resourceId:'b',remainingQuantity:1}]
const garments:Kimono[]=[{id:'f1',name:'缺貨紅花',gender:'FEMALE',color:'red',imageUrl:null},{id:'f2',name:'有貨紫花',gender:'FEMALE',color:'purple',imageUrl:null,outfitPreviews:[{beltId:'b',beltName:'腰帶',imageUrl:'/actual.png'}]},{id:'m1',name:'男生',gender:'MALE',color:'blue',imageUrl:null}]
const belts:Belt[]=[{id:'b',name:'腰帶',price:1,category:'BELT'}]
const plan={optionalBeltIds:['b']} as Plan
describe('live stock before review',()=>{
 it('reads actual camelCase and older snake_case fields and fails closed for missing data',()=>{
  expect(stockLeft(rows,'KIMONO','f2')).toBe(1)
  expect(stockLeft([{kind:'KIMONO',resource_id:'f2',remaining_quantity:2}],'KIMONO','f2')).toBe(2)
  expect(stockLeft(null,'KIMONO','f2')).toBe(0);expect(stockLeft(rows,'KIMONO','not-in-store')).toBe(0)
 })
 it('offers only sufficient same-role substitutes, accounting for other guests sharing one SKU',()=>{
  expect(availableKimonos(people[0],people,garments,rows).map(k=>k.id)).toEqual(['f2'])
  const shared=[people[0],{...people[0],id:'other',kimonoId:'f2'}]
  expect(availableKimonos(shared[0],shared,garments,rows)).toEqual([])
  expect(stockProblems(shared,rows)).toContain('f1')
 })
 it('checks collective quantities and never consumes optional belt stock for a basic belt',()=>{
  expect(stockProblems([{...people[0],kimonoId:'f2'},people[1]],rows)).toEqual([])
  expect(stockProblems([{...people[0],kimonoId:'f2'},{...people[0],id:'other',kimonoId:'f2'}],rows)).toEqual(['f2'])
  expect(stockProblems(people,null)).toHaveLength(1)
 })
 it('only offers allowed compatible stocked belts and never male accessories',()=>{
  expect(availableBelts({...people[0],kimonoId:'f2'},people,belts,plan,garments[1],rows)).toEqual(belts)
  expect(availableBelts(people[0],people,belts,plan,garments[0],rows)).toEqual([])
  expect(availableBelts(people[1],people,belts,plan,garments[1],rows)).toEqual([])
  expect(availableBelts(people[0],people,belts,{...plan,optionalBeltIds:[]},garments[1],rows)).toEqual([])
 })
 it('names the unavailable selection without silently replacing it',()=>{
  expect(stockMessage(people,rows,garments,belts)).toContain('缺貨紅花')
  expect(people[0].kimonoId).toBe('f1')
 })
})
