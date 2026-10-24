import type { Belt, Kimono, Participant, Plan } from './domain'
export type StockRow = {kind:string;resourceId?:string;resource_id?:string;remainingQuantity?:number;remaining_quantity?:number}
export function stockLeft(rows:StockRow[]|null,kind:string,id:string):number {
 const row=rows?.find(r=>r.kind===kind&&(r.resourceId??r.resource_id)===id)
 const n=row?.remainingQuantity??row?.remaining_quantity
 return typeof n==='number'&&Number.isFinite(n)?Math.max(0,n):0
}
export function stockProblems(people:Participant[],rows:StockRow[]|null):string[] {
 if(rows===null)return ['當日庫存暫時無法確認，請在此步驟重試。']
 const used=new Map<string,number>();const missing:string[]=[]
 for(const p of people)for(const [kind,id] of [['KIMONO',p.kimonoId],...(p.role==='FEMALE'&&p.beltId?[['BELT',p.beltId]]:[])]){
  const key=kind+':'+id;const count=(used.get(key)??0)+1;used.set(key,count)
  if(!id||stockLeft(rows,kind,id)<count)missing.push(id)
 }
 return [...new Set(missing)]
}
export function availableKimonos(person:Participant,people:Participant[],items:Kimono[],rows:StockRow[]|null):Kimono[] {
 return items.filter(k=>k.gender===person.role&&stockLeft(rows,'KIMONO',k.id)>people.filter(p=>p.id!==person.id&&p.kimonoId===k.id).length)
}
export function availableBelts(person:Participant,people:Participant[],items:Belt[],plan:Plan,garment:Kimono|undefined,rows:StockRow[]|null):Belt[] {
 if(person.role!=='FEMALE')return []
 const allowed=new Set([...(plan.includedBeltIds??[]),...(plan.optionalBeltIds??[])])
 return items.filter(b=>allowed.has(b.id)&&!!garment?.outfitPreviews?.some(v=>v.beltId===b.id)&&stockLeft(rows,'BELT',b.id)>people.filter(p=>p.id!==person.id&&p.role==='FEMALE'&&p.beltId===b.id).length)
}
export function stockMessage(people:Participant[],rows:StockRow[]|null,kimonos:Kimono[],belts:Belt[],plan?:Plan):string {
 const problems=stockProblems(people,rows)
 if(plan)for(const p of people)if(p.role==='FEMALE'&&p.beltId&&!availableBelts(p,people,belts,plan,kimonos.find(k=>k.id===p.kimonoId),rows).some(b=>b.id===p.beltId))problems.push(p.beltId)
 if(!problems.length)return ''
 if(rows===null)return problems[0]
 const names=problems.map(id=>[...kimonos,...belts].find(x=>x.id===id)?.name??'所選搭配')
 return `${names.join('、')}當日數量不足，請點選有庫存的搭配圖片重新選擇；其他資料已保留。`
}
