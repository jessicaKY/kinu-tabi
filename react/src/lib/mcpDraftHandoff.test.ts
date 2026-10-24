import { describe, expect, it } from 'vitest'
import { restoreMcpDraft,parseBookingHandoff,resolveBookingHandoff } from './mcpDraftHandoff'
import type { Draft } from './domain'
const draft: Draft = {
  planId:'plan-couple',city:'kyoto',storeId:'store-kyoto-gion',date:'2026-10-31',slot:'actual-slot',
  participants:[{id:'female_1',role:'FEMALE',kimonoId:'female',beltId:null},{id:'male_1',role:'MALE',kimonoId:'male',beltId:null}],
  photography:false,name:'測試會員',email:'member@example.invalid',phone:'+886900000000',acceptedPolicy:true,version:2,
}
describe('MCP website handoff',()=>{
  it('preserves selections and contact data but always requires a fresh policy confirmation',()=>{
    const result=restoreMcpDraft(draft,'owned-draft','plan-couple')
    expect(result).toEqual({...draft,draftId:'owned-draft',acceptedPolicy:false})
    expect(draft.acceptedPolicy).toBe(true)
  })
  it('rejects a link pointing to a different plan',()=>{
    expect(()=>restoreMcpDraft(draft,'owned-draft','plan-classic')).toThrow('草稿與所選方案不符')
  })
  it('does not let incomplete or invalid participants enter review',()=>{
    expect(()=>restoreMcpDraft({...draft,phone:''},'id',draft.planId)).toThrow('草稿資料不完整')
    expect(()=>restoreMcpDraft({...draft,participants:[{...draft.participants[1],beltId:'belt'}]},'id',draft.planId)).toThrow('男生無可選配件')
  })
})

const payload={...draft,v:1,slot:'10:00',participants:draft.participants.map(p=>({...p,kimonoId:p.role==='FEMALE'?'紅花和服':'男生和服'}))}
const plan={id:draft.planId,name:'情侶',city:'kyoto',kind:'COUPLE' as const,role:'FEMALE' as const,price:100,image:'',description:'',optionalBeltIds:['belt'],optionalPhotographyOptionIds:['photo-outdoor']}
const stores=[{id:draft.storeId,name:'京都',city:'kyoto'}]
const kimonos=[{id:'female',name:'紅花和服',gender:'FEMALE' as const,color:'red',imageUrl:null},{id:'male',name:'男生和服',gender:'MALE' as const,color:'black',imageUrl:null}]
const slots=[{id:'actual-slot',startTime:'2026-10-31T10:00:00+09:00',available:true}]
const resolve=(p=payload,available=slots)=>resolveBookingHandoff(parseBookingHandoff(JSON.stringify(p)),plan,stores,kimonos,[],available,'2026-10-24',[{kind:'KIMONO',resourceId:'female',remainingQuantity:1},{kind:'KIMONO',resourceId:'male',remainingQuantity:1}])
describe('Disconnected assistant full six-step handoff',()=>{
 it('requires every contact field, per-person selection and explicit photography choice',()=>{
  for(const key of ['name','email','phone','storeId','slot','photography'])expect(()=>parseBookingHandoff(JSON.stringify({...payload,[key]:undefined}))).toThrow()
  expect(()=>parseBookingHandoff(JSON.stringify({...payload,participants:[{role:'FEMALE',kimonoId:'female'}]}))).toThrow()
 })
 it('strips untrusted payment, quote, cloud IDs and policy while preserving all six-step inputs',()=>{
  const parsed=parseBookingHandoff(JSON.stringify({...payload,draftId:'foreign',acceptedPolicy:true,price:1,paymentStatus:'PAID'}))
  expect(parsed).not.toHaveProperty('draftId');expect(parsed).not.toHaveProperty('acceptedPolicy');expect(parsed).not.toHaveProperty('price');expect(parsed).not.toHaveProperty('paymentStatus')
  const result=resolve()
  expect(result.step).toBe(5)
  expect(result.draft).toEqual({...draft,slot:'actual-slot',acceptedPolicy:false,version:undefined})
 })
 it('retains contact and selections when the desired slot is unavailable, returning only to date/time',()=>{
  const result=resolve(payload,[])
  expect(result.step).toBe(1);expect(result.draft.slot).toBe('');expect(result.draft.name).toBe(draft.name);expect(result.draft.email).toBe(draft.email);expect(result.draft.participants[0].kimonoId).toBe('female')
 })
 it('does not guess an unknown kimono or silently complete a missing belt',()=>{
  const result=resolve({...payload,participants:[{...payload.participants[0],kimonoId:'unknown'},payload.participants[1]]})
  expect(result.step).toBe(2);expect(result.draft.name).toBe(draft.name)
  expect(resolve({...payload,participants:[{...payload.participants[0],beltId:'unknown'},payload.participants[1]]}).step).toBe(2)
 })
 it('rejects impossible dates, invalid email, duplicate/additional people and male accessories',()=>{
  for(const bad of [{date:'2026-02-31'},{email:'invalid'},{participants:Array(4).fill(payload.participants[0])},{participants:[{...payload.participants[1],beltId:'belt'}]}])expect(()=>parseBookingHandoff(JSON.stringify({...payload,...bad}))).toThrow()
 })
})

describe('Handoff live stock gate',()=>{
 it('keeps all contact and chosen data at step three when stock is missing or unknown',()=>{
  for(const inventory of [null,[],[{kind:'KIMONO',resourceId:'female',remainingQuantity:0},{kind:'KIMONO',resourceId:'male',remainingQuantity:1}]]){
   const result=resolveBookingHandoff(parseBookingHandoff(JSON.stringify(payload)),plan,stores,kimonos,[],slots,'2026-10-24',inventory)
   expect(result.step).toBe(2);expect(result.draft.name).toBe(draft.name);expect(result.draft.email).toBe(draft.email);expect(result.draft.phone).toBe(draft.phone);expect(result.draft.participants.map(p=>p.kimonoId)).toEqual(['female','male']);expect(result.draft.acceptedPolicy).toBe(false)
  }
 })
})
