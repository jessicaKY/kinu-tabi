import { describe, expect, it } from 'vitest'
import { restoreMcpDraft } from './mcpDraftHandoff'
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
