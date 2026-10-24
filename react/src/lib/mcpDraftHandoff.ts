import { stockMessage, type StockRow } from './bookingInventory'
import { validateParticipants, planCities, type Draft, type Plan, type Kimono, type Belt, type Participant } from './domain'

// A disconnected assistant may transport preferences, never an authenticated draft or quote.
export type BookingHandoff = Omit<Draft, 'acceptedPolicy'|'version'|'draftId'> & { v: 1 }
export const handoffStorageKey = (id: string) => 'kinu:mcp-handoff:'+id
export function parseBookingHandoff(raw: string): BookingHandoff {
  if(raw.length>12000)throw new Error('預約帶入資料過長。')
  const p=JSON.parse(raw)
  const text=(s:unknown,max=128):s is string=>typeof s==='string'&&!!s.trim()&&s.length<=max
  if(p.v!==1||!text(p.planId)||!['tokyo','kyoto'].includes(p.city)||!text(p.storeId)||!text(p.date)||!/^\d{4}-\d{2}-\d{2}$/.test(p.date)||!text(p.slot)||typeof p.photography!=='boolean'||!text(p.name,40)||!text(p.email,40)||! /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(p.email)||!text(p.phone,16)||!/^\+?[1-9][0-9]{3,14}$/.test(p.phone)||!Array.isArray(p.participants))throw new Error('帶入資料不完整，請補齊門市、方案、日期時段、搭配、攝影及姓名、Email、含國碼電話。')
  if(!Number.isFinite(Date.parse(p.date+'T00:00:00Z'))||new Date(p.date+'T00:00:00Z').toISOString().slice(0,10)!==p.date)throw new Error('請提供有效日期。')
  const participants:Participant[]=p.participants.map((person:Record<string,unknown>,i:number)=>({id:'guest_'+(i+1),role:person.role as 'FEMALE'|'MALE',kimonoId:person.kimonoId as string,beltId:person.beltId as string|null}))
  validateParticipants(participants)
  if(participants.some(person=>!text(person.kimonoId)||!(person.beltId===null||text(person.beltId))))throw new Error('請為每位旅客確認和服及腰帶選擇；基本腰帶使用 null。')
  // Whitelist only form inputs: never trust draft IDs, prices, policy or payment state.
  return {v:1,planId:p.planId,city:p.city,storeId:p.storeId,date:p.date,slot:p.slot,participants,photography:p.photography,name:p.name.trim(),email:p.email.trim(),phone:p.phone}
}
export function handoffMatch<T extends {id:string;name?:string}>(items:T[],value:string):T|undefined {
  const exact=items.find(item=>item.id===value)
  if(exact)return exact
  const names=items.filter(item=>item.name===value)
  return names.length===1?names[0]:undefined
}
export function resolveBookingHandoff(p:BookingHandoff,plan:Plan,stores:{id:string;name:string;city:string}[],kimonos:Kimono[],belts:Belt[],slots:{id:string;label?:string;startTime?:string;available?:boolean;capacitySufficient?:boolean;bookingEnabled?:boolean}[],today:string,inventory:StockRow[]|null=null):{draft:Draft;step:number;message:string} {
  const store=handoffMatch(stores.filter(s=>s.city.toLowerCase()===p.city&&planCities(plan).includes(p.city)&&(!plan.storeIds||plan.storeIds.includes(s.id))),p.storeId)
  const candidates=slots.filter(s=>s.available!==false&&s.capacitySufficient!==false&&s.bookingEnabled!==false&&(s.id===p.slot||s.label===p.slot||s.startTime===p.slot||s.startTime?.slice(11,16)===p.slot))
  const slot=candidates.length===1?candidates[0]:undefined
  const allowed=new Set([...(plan.includedBeltIds??[]),...(plan.optionalBeltIds??[])])
  const participants=p.participants.map((person,i)=>({...person,id:plan.kind==='COUPLE'&&i<2?(i===0?'female_1':'male_1'):'guest_'+(i+1),kimonoId:handoffMatch(kimonos.filter(k=>k.gender===person.role),person.kimonoId)?.id??'',beltId:person.beltId?handoffMatch(belts.filter(b=>allowed.has(b.id)),person.beltId)?.id??null:null}))
  let step=5
  if(plan.id!==handoffMatch([plan],p.planId)?.id||!store||p.participants.length<(plan.kind==='COUPLE'?2:1))step=0
  else if(p.date<today||!slot)step=1
  else if(participants.some((person,i)=>!person.kimonoId||(p.participants[i].beltId&&!person.beltId))||(plan.kind==='COUPLE'&&(participants[0].role!=='FEMALE'||participants[1].role!=='MALE')))step=2
  else if(stockMessage(participants,inventory,kimonos,belts,plan))step=2
  else if(p.photography&&!plan.includedPhotographyOptionIds?.includes('photo-outdoor')&&!plan.optionalPhotographyOptionIds?.includes('photo-outdoor'))step=3
  const draft:Draft={planId:plan.id,city:p.city,storeId:store?.id??'',date:p.date,slot:slot?.id??'',participants,photography:p.photography&&(!!plan.includedPhotographyOptionIds?.includes('photo-outdoor')||!!plan.optionalPhotographyOptionIds?.includes('photo-outdoor')),name:p.name,email:p.email,phone:p.phone,acceptedPolicy:false}
  return {draft,step,message:step===2&&stockMessage(participants,inventory,kimonos,belts,plan)?stockMessage(participants,inventory,kimonos,belts,plan):step===5?'已帶入對話中的完整預約資料，請確認摘要與取消政策，再取得正式報價。尚未保留名額或成立預約。':'已保留對話中的搭配與聯絡資料；部分選項目前無法核實，請從此步驟修正，再確認摘要。'}
}

// Only a successful, owned draft response can enter review; policies stay unchecked.
export function restoreMcpDraft(value: Draft, draftId: string, planId: string): Draft {
  if (value.planId !== planId) throw new Error('草稿與所選方案不符，請使用原草稿連結。')
  validateParticipants(value.participants)
  if (!value.storeId || !value.date || !value.slot || !value.name || !value.email || !value.phone || value.participants.some(p => !p.id || !p.kimonoId)) {
    throw new Error('草稿資料不完整，請重新確認預約資料。')
  }
  return { ...value, draftId, acceptedPolicy: false }
}
