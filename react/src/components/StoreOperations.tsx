import { useTranslation } from '../lib/i18n'
import { useState } from 'react'
import { Button, Field, Notice, inputClass } from './ui'
import { usePrivateResource } from '../lib/hooks'
import { useAuth } from '../lib/auth'
import { request } from '../lib/api'

export function InventorySummary({date}: {date:string}){
  const t = useTranslation()

 const data=usePrivateResource<{storeId:string;resourceId:string;name:string;quantity:number;held:number;paymentPending:number;reserved:number;unavailable:number;remaining:number}[]>('/api/admin/inventory-summary'+(date?'?date='+encodeURIComponent(date):''),[])
 return <details className="border border-line p-5"><summary className="text-sm">{t("商品數量與保留摘要")}</summary>{t(data.error&&<Notice tone="error">{t(data.error)}</Notice>)}<div className="mt-5 grid gap-4 sm:grid-cols-2">{t(data.data.map(r=><div key={r.storeId+r.resourceId} className="border border-line p-4 text-xs leading-7"><p>{t(r.name)} · {t(r.storeId==='store-tokyo-asakusa'?'東京・淺草':'京都・祇園')}</p><p>{t("總量")} {t(r.quantity)}{t("／暫留")} {t(r.held)}{t("／付款確認中")} {t(r.paymentPending)}{t("／正式保留")} {t(r.reserved)}</p><p>{t("整備等不可用")} {t(r.unavailable)}{t("／可預約")} {t(r.remaining)}</p></div>))}</div></details>
}

export function SlotAvailability({label,capacity,remaining,closed}: {label:string;capacity?:number;remaining?:number;closed:boolean}){
 const t=useTranslation()
 const availability=closed?'已關閉':remaining===0?'已額滿':remaining===undefined?'名額待確認':`還可預約 ${remaining} 人`
 return <div className="mt-3"><p className="text-xs">{t(label)}</p><p className="mt-1 text-sm font-medium">{t(availability)}</p><p className="mt-1 text-xs text-muted">{t(capacity===undefined?'人數上限待確認':`此時段最多接待 ${capacity} 人`)}</p></div>
}

export function SlotEditor({row,onSaved}: {row:{id?:string;slotId?:string;capacity?:number;photographyCapacity?:number;isActive?:boolean};onSaved:()=>void}){
  const t = useTranslation()

 const auth=useAuth();const[capacity,setCapacity]=useState(String(row.capacity??0));const[photo,setPhoto]=useState(String(row.photographyCapacity??0));const[message,setMessage]=useState('');const[busy,setBusy]=useState(false)
 async function save(isActive?:boolean){setBusy(true);try{await request('/api/admin/slots/'+encodeURIComponent(row.slotId??row.id??''),{method:'PATCH',token:await auth.token(),body:isActive===undefined?{capacity:Number(capacity),photographyCapacity:Number(photo)}:{isActive}});setMessage('場次已更新。');onSaved()}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
 return <details className="mt-5 border-t border-line pt-4"><summary className="text-sm">{t("維護名額與開放狀態")}</summary><div className="mt-5 grid gap-4 sm:grid-cols-2"><Field label={t("和服預約人數上限")}><input className={inputClass} type="number" min="0" max="100" value={capacity} onChange={e=>setCapacity(e.target.value)}/></Field><Field label={t("外拍預約人數上限")}><input className={inputClass} type="number" min="0" max="100" value={photo} onChange={e=>setPhoto(e.target.value)}/></Field></div><div className="mt-4 flex flex-wrap gap-3"><Button disabled={busy} onClick={()=>void save()}>{t("儲存名額")}</Button><Button disabled={busy} onClick={()=>void save(!row.isActive)}>{t(row.isActive?'關閉場次':'開放場次')}</Button></div>{t(message&&<p role="status" className="mt-3 text-sm">{t(message)}</p>)}</details>
}
