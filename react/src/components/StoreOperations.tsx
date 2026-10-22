import { useState } from 'react'
import { Button, Field, Notice, inputClass } from './ui'
import { usePrivateResource } from '../lib/hooks'
import { useAuth } from '../lib/auth'
import { request } from '../lib/api'

export function InventorySummary({date}: {date:string}){
 const data=usePrivateResource<{storeId:string;resourceId:string;name:string;quantity:number;held:number;paymentPending:number;reserved:number;unavailable:number;remaining:number}[]>('/api/admin/inventory-summary'+(date?'?date='+encodeURIComponent(date):''),[])
 return <details className="border border-line p-5"><summary className="text-sm">商品數量與保留摘要</summary>{data.error&&<Notice tone="error">{data.error}</Notice>}<div className="mt-5 grid gap-4 sm:grid-cols-2">{data.data.map(r=><div key={r.storeId+r.resourceId} className="border border-line p-4 text-xs leading-7"><p>{r.name} · {r.storeId==='store-tokyo-asakusa'?'東京・淺草':'京都・祇園'}</p><p>總量 {r.quantity}／暫留 {r.held}／付款確認中 {r.paymentPending}／正式保留 {r.reserved}</p><p>整備等不可用 {r.unavailable}／可預約 {r.remaining}</p></div>)}</div></details>
}

export function SlotEditor({row,onSaved}: {row:{id?:string;slotId?:string;capacity?:number;photographyCapacity?:number;isActive?:boolean};onSaved:()=>void}){
 const auth=useAuth();const[capacity,setCapacity]=useState(String(row.capacity??0));const[photo,setPhoto]=useState(String(row.photographyCapacity??0));const[message,setMessage]=useState('');const[busy,setBusy]=useState(false)
 async function save(isActive?:boolean){setBusy(true);try{await request('/api/admin/slots/'+encodeURIComponent(row.slotId??row.id??''),{method:'PATCH',token:await auth.token(),body:isActive===undefined?{capacity:Number(capacity),photographyCapacity:Number(photo)}:{isActive}});setMessage('場次已更新。');onSaved()}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
 return <details className="mt-5 border-t border-line pt-4"><summary className="text-sm">維護名額與開放狀態</summary><div className="mt-5 grid gap-4 sm:grid-cols-2"><Field label="接待人數上限"><input className={inputClass} type="number" min="0" max="100" value={capacity} onChange={e=>setCapacity(e.target.value)}/></Field><Field label="攝影人數上限"><input className={inputClass} type="number" min="0" max="100" value={photo} onChange={e=>setPhoto(e.target.value)}/></Field></div><div className="mt-4 flex flex-wrap gap-3"><Button disabled={busy} onClick={()=>void save()}>儲存名額</Button><Button disabled={busy} onClick={()=>void save(!row.isActive)}>{row.isActive?'關閉場次':'開放場次'}</Button></div>{message&&<p role="status" className="mt-3 text-sm">{message}</p>}</details>
}
