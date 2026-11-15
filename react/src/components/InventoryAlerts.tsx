import {useEffect,useRef,useState} from 'react'
import {Link} from 'react-router-dom'
import {usePrivateResource} from '../lib/hooks'
import {useAuth} from '../lib/auth'
import {request,actionKey} from '../lib/api'
import {Panel,Button,Field,Select,Notice,inputClass} from './ui'
import {formatBookingTime} from '../lib/bookingTime'
import {nextInventoryDay,japanDay,stockAlertTitle,blockedDescription,handlingLabels,type StockAlert} from '../lib/inventoryAlerts'
type Entry={actorUid?:string;action:string;createdAt:string;details:{reason?:string;resourceId?:string;bookingNo?:string;handlingAction?:keyof typeof handlingLabels;note?:string}}
type Report={storeId:string;date:string;asOf:string;alerts:StockAlert[];history:Entry[]}
function CheckHeading({day}:{day:string}) {
 return <><h3 className="font-serif text-xl">次日履約檢查｜{day}</h3><p className="mt-2 text-sm text-muted">依上方庫存查詢日期，自動檢查下一天的履約風險。以目前登記的實物狀態核對，不代表過去日期的庫存快照；收店時請一併確認現場實物。</p></>
}
function CheckDate({day}:{day:string}) {
 return <div><p className="text-sm">檢查服務日期（日本時間）</p><p className="mt-2 min-h-11 py-3 text-sm"><time dateTime={day}>{day}</time>（自動帶入）</p></div>
}
export function InventoryAlerts({store,inventoryDay,onBusyChange,onManualRefresh}:{store:string;inventoryDay:string;onBusyChange:(busy:boolean)=>void;onManualRefresh:()=>void}) {
 const day=nextInventoryDay(inventoryDay)
 if(!day||day<japanDay())return <Panel><CheckHeading day={day}/><div className="mt-4 flex flex-wrap items-end gap-3"><CheckDate day={day}/><Button disabled>保存收店檢查紀錄</Button><Button disabled>更新檢查結果</Button></div><p className="mt-3 text-sm">不提供歷史履約風險推算。請在上方選擇日期，讓次日檢查日期為今天或未來日期。</p></Panel>
 return <CurrentInventoryAlerts key={store+day} store={store} day={day} onBusyChange={onBusyChange} onManualRefresh={onManualRefresh}/>
}
function CurrentInventoryAlerts({store,day,onBusyChange,onManualRefresh}:{store:string;day:string;onBusyChange:(busy:boolean)=>void;onManualRefresh:()=>void}) {
 const auth=useAuth()
 const data=usePrivateResource<Report|null>('/api/admin/inventory-checks?storeId='+encodeURIComponent(store)+'&date='+encodeURIComponent(day),null)
 const [selected,setSelected]=useState<StockAlert|null>(null);const [action,setAction]=useState<keyof typeof handlingLabels>('PHYSICAL_CHECKED');const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [message,setMessage]=useState('')
 const [bookingNo,setBookingNo]=useState('')
 // Poll while visible; background tabs do not need repeated requests. Existing data remains visible.
 const reload=useRef(data.reload);reload.current=data.reload
 useEffect(()=>{const id=setInterval(()=>{if(document.visibilityState==='visible')reload.current()},30000);return()=>clearInterval(id)},[])
 async function save(record: boolean) {
  if(busy)return;setBusy(true);onBusyChange(true);setError('');setMessage('')
  try {await request('/api/admin/inventory-checks'+(record?'/actions':''),{method:'POST',token:await auth.token(),key:actionKey(),body:record&&selected?{storeId:store,date:day,kind:selected.kind,resourceId:selected.resourceId,action,note:note.trim(),bookingNo:bookingNo||null}:{storeId:store,date:day}});setMessage(record?'已記錄處理進度；庫存狀態及預約分配未變更。':'已保存本次收店檢查；請核對現場實物。');setSelected(null);setNote('');setBookingNo('');data.reload()}catch(e){setError((e as Error).message)}finally{setBusy(false);onBusyChange(false)}
 }
 const valid=data.data?.storeId===store&&data.data?.date===day
 const report=valid?data.data:null
 return <Panel><CheckHeading day={day}/>
 <div className="mt-4 flex flex-wrap items-end gap-3"><CheckDate day={day}/><Button disabled={busy||data.loading||!report} onClick={()=>void save(false)}>保存收店檢查紀錄</Button><Button disabled={busy||data.loading} onClick={()=>{onManualRefresh();data.reload()}}>更新檢查結果</Button></div>
 {(error||data.error)&&<div className="mt-3" role="alert"><Notice tone="error">{error||data.error}</Notice></div>}{message&&<p role="status" className="mt-3 text-sm">{message}</p>}
 {data.loading&&!report&&<p className="mt-3 text-sm">正在核對庫存…</p>}
 {report&&<><p className="mt-3 text-xs text-muted">檢查時間：{new Date(report.asOf).toLocaleString('zh-TW',{timeZone:'Asia/Tokyo'})}（日本時間）</p>
 {report.alerts.length===0?<p className="mt-3 text-sm">目前登記狀態未發現庫存差異；仍需門市核對實物。</p>:report.alerts.map(a=><article key={a.kind+a.resourceId} className="mt-4 border-t border-line pt-4"><h4 className="font-medium">{stockAlertTitle(a,day)}</h4><p className="mt-2 text-sm">登記庫存 {a.baseline} 件，目前可提供 {a.serviceable} 件；{blockedDescription(a)}。{day} 已有 {a.confirmedDemand} 件預約{a.pendingDemand?`，另有 ${a.pendingDemand} 件預約／付款保留`:''}。</p><p className="mt-2 text-sm">請確認實物狀態，並安排替代商品或聯絡客人。</p>
 {(a.bookings?.length??0)>0?<div className="mt-3 space-y-2"><h5 className="text-sm font-medium">需核對的預約</h5>{a.bookings!.map(booking=><div key={booking.bookingNo} className="flex flex-wrap items-start justify-between gap-3 border-l-2 border-line pl-3 text-sm"><div><p>{booking.name||'姓名未提供'} · {formatBookingTime(booking.startTime,'')||booking.date}</p><p className="mt-1 break-all text-xs text-muted">{booking.bookingNo}{booking.assignedUnavailable?' · 已分配單件目前不可用':' · 同款預約，需核對可提供數量'}</p></div><Link className="underline" to={'/admin/bookings/'+encodeURIComponent(booking.bookingNo)}>查看預約／聯絡資料</Link></div>)}</div>:a.bookingNos.length>0?<p className="mt-2 break-words text-sm">需核對的預約：{a.bookingNos.map(id=><Link key={id} className="mr-3 underline" to={'/admin/bookings/'+encodeURIComponent(id)}>{id}</Link>)}</p>:null}
 {a.affectedBookings.length>0&&<p className="mt-2 text-sm">已有預約分配到不可用的單件；即使同款仍有餘量，也須確認換件。</p>}
 <Button className="mt-3" disabled={busy} onClick={()=>{setSelected(a);setNote('');setBookingNo('');setAction('PHYSICAL_CHECKED')}}>記錄處理進度</Button>
 {selected?.kind===a.kind&&selected.resourceId===a.resourceId&&<form className="mt-3 space-y-3" onSubmit={e=>{e.preventDefault();void save(true)}}><Field label="處理進度"><Select value={action} disabled={busy} onChange={e=>setAction(e.target.value as keyof typeof handlingLabels)}>{Object.entries(handlingLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}</Select></Field><Field label={action==='CUSTOMER_CONTACTED'?'已聯絡的預約（必選）':'對應預約（選填）'}><Select value={bookingNo} required={action==='CUSTOMER_CONTACTED'} disabled={busy} onChange={e=>setBookingNo(e.target.value)}><option value="">{action==='CUSTOMER_CONTACTED'?'請選擇預約':'整項庫存，未指定預約'}</option>{(a.bookings??a.bookingNos.map(id=>({bookingNo:id,name:''}))).map(b=><option key={b.bookingNo} value={b.bookingNo}>{b.name?b.name+' · ':''}{b.bookingNo}</option>)}</Select></Field><Field label="實際處理內容（必填）"><textarea className={inputClass} required maxLength={500} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></Field><p className="text-xs text-muted">此紀錄不會關閉異常、替換預約商品或把商品改成可用；實際處理完成後仍須更新對應紀錄。</p><Button type="submit" disabled={busy||!note.trim()||(action==='CUSTOMER_CONTACTED'&&!bookingNo)}>保存處理紀錄</Button></form>}
 </article>)}
 {report.history.length>0&&<details className="mt-4 border-t border-line pt-3"><summary className="cursor-pointer text-sm">檢查與處理紀錄（最近 30 筆）</summary>{report.history.map((h,i)=><p key={i} className="mt-2 break-words text-xs">{new Date(h.createdAt).toLocaleString('zh-TW',{timeZone:'Asia/Tokyo'})} · {h.action==='INVENTORY_CHECK'?(h.details.reason==='STORE_CLOSE'?'店員收店檢查':h.details.reason==='CLOSING_AUTO'?'系統收店檢查':'系統自動複查'):handlingLabels[h.details.handlingAction!]??'處理紀錄'}{h.actorUid?` · ${h.actorUid==='SYSTEM'?'系統':h.actorUid}`:''}{h.details.resourceId?` · ${h.details.resourceId}`:''}{h.details.bookingNo?` · 預約 ${h.details.bookingNo}`:''}{h.details.note?` · ${h.details.note}`:''}</p>)}</details>}
 </>}
 </Panel>
}
