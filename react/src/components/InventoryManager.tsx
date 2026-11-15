import '../admin-mobile.css'
import { InventoryAlerts } from './InventoryAlerts'
import { useEffect, useRef, useState } from 'react'
import { needsReturnedPreparation } from '../lib/returnedPreparation'
import { InventoryCalendar } from './InventoryCalendar'
import { Link, useParams, useLocation } from 'react-router-dom'
import { Button, Field, Notice, Panel, Select, Modal, Loading, inputClass } from './ui'
import { usePrivateResource } from '../lib/hooks'
import { useAuth } from '../lib/auth'
import { request, actionKey } from '../lib/api'
import { bookingStatus } from './BookingTransactions'
import { inventoryForDate, reservationIds, groupInventory, inventoryBookingState, dailyBookingCount } from '../lib/inventoryDate'

type Unit = { inventoryId:string; resourceId:string; name:string; storeId:string; storeName:string; imageUrl:string; gender?:string; kind:string; status:string; availability:string; allocations:{bookingNo:string;date:string;status:string;released:boolean}[]; reservations:{bookingNo?:string;status:string;bookingStatus?:string;expiresAt:string}[]; rentals:{id:string;bookingNo:string;startedAt:string;returnedAt?:string;overdue?:boolean}[]; affectedBookings?:{bookingNo:string;date:string}[]; audits:{action:string;createdAt:string;details:{old?:string;new?:string;reason?:string}}[] }
const states:Record<string,string>={AVAILABLE:'可用',RENTED:'出借中',CLEANING:'清潔中',MAINTENANCE:'維修中',INACTIVE:'停用／遺失'}
const inventoryRecordStatus=(status:string)=>({SERVICE_ENDED:'已到場、未完成服務（已結案）',CANCELLED:'預約已取消',NO_SHOW:'客人未到場',REDEEMED:'已完成核銷，尚未借出',RENTED:'客人借用中',RETURNED:'衣服已歸還',COMPLETED:'衣服已歸還'} as Record<string,string>)[status]??bookingStatus(status)
const japanDate=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo'}).format(new Date())
const time=(value:string)=>new Date(value).toLocaleString('zh-TW',{timeZone:'Asia/Tokyo'})
const booking=(id:string)=><Link className="underline" to={'/admin/bookings/'+encodeURIComponent(id)}>{id}</Link>
function ReservedFor({id,label,count=1}:{id:string;label:string;count?:number}) {
 const detail=usePrivateResource<{contact?:{name?:string}}>('/api/admin/bookings/'+encodeURIComponent(id),{})
 const name=detail.loading?'姓名載入中…':detail.error?'姓名讀取失敗':detail.data.contact?.name?.trim()||'未填姓名'
 return <p className="mt-2 break-words text-sm"><strong>{booking(id)}，{name}</strong> {label}{count>1?` ${count} 件`: ''}。{detail.error&&<button className="ml-2 underline" onClick={detail.reload}>重試</button>}</p>
}
function DateReservation({row,day,units=[row]}:{row:Unit;day:string;units?:Unit[]}) {
 const ids=[...new Set(units.flatMap(unit=>reservationIds(unit,day)))]
 const pending=units.filter(unit=>unit.reservations.some(r=>!r.bookingNo))
 if(ids.length)return <>{ids.flatMap(id=>{const counts=new Map<string,number>();for(const unit of units.filter(u=>reservationIds(u,day).includes(id))){const label=inventoryBookingState(unit,id,day);counts.set(label,(counts.get(label)??0)+1)}return [...counts].map(([label,count])=><ReservedFor key={day+row.storeId+id+label} id={id} label={label} count={count}/>)})}{pending.length>0&&<p className="mt-2 text-sm">預約／付款確認中：{pending.length} 件</p>}</>
 if(pending.length)return <p className="mt-2 text-sm">預約／付款確認中：{pending.length} 件</p>
 const label=units.some(unit=>unit.availability==='AVAILABLE')? day+' 可預約' : row.availability==='AVAILABLE'?day+' 可預約':row.status!=='AVAILABLE'?day+' 不能預約：'+(states[row.status]??row.status):row.reservations.some(r=>r.status==='HELD')?'有人正在預約，暫時不能接單':'付款確認中，暫時不能接單'
 return <p className="mt-2 text-sm">{label}</p>
}
export function InventoryManager(){
 const auth=useAuth();const {recordId}=useParams();const location=useLocation()
 // Navigation carries identifiers only; fresh inventory still decides what needs preparation.
 const candidate=location.state?.preparationTarget
 const target=candidate&&['store-tokyo-asakusa','store-kyoto-gion'].includes(candidate.storeId)&&typeof candidate.rentalId==='string'&&Array.isArray(candidate.inventoryIds)&&candidate.inventoryIds.every((id:unknown)=>typeof id==='string')?candidate as {storeId:string;rentalId:string;inventoryIds:string[]}:null
 const inventoryRoot=useRef<HTMLDivElement>(null)
 const positioned=useRef<string|null>(null)
 const [targetActive,setTargetActive]=useState(true)
 const [checkBusy,setCheckBusy]=useState(false)
 const [expandedRecords,setExpandedRecords]=useState<Record<string,boolean>>({})
 const [store,setStore]=useState(target?.storeId??'store-tokyo-asakusa');const [day,setDay]=useState(japanDate);const [keyword,setKeyword]=useState('')
 const [editingUnits,setEditingUnits]=useState<Unit[]>([])
 const [editing,setEditing]=useState<Unit|null>(null);const [state,setState]=useState('CLEANING');const [reason,setReason]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false)
 const context=JSON.stringify([store,day,keyword])
 const [continuation,setContinuation]=useState<{context:string;rows:Unit[];height:number;cardHeights:Record<string,number>;inventoryId:string;message:string}|null>(null)
 const continuing=continuation?.context===context?continuation:null
 const data=usePrivateResource<Unit[]>('/api/admin/inventory?current=true&storeId='+encodeURIComponent(store)+'&date='+encodeURIComponent(day),[])
 const displayed=continuing&&(data.loading||data.error)?continuing.rows:data.data??[]
 const refreshing=!!continuing&&data.loading
 const rows=displayed.filter(row=>row.storeId===store).map(row=>inventoryForDate(row,day));const groups=groupInventory(rows);const ready=!data.loading&&!data.error
 const isTarget=(unit:Unit)=>targetActive&&target?.storeId===store&&target.inventoryIds.includes(unit.inventoryId)&&needsReturnedPreparation(unit,target.rentalId)
 useEffect(()=>{
   if(!targetActive||!target||!ready||store!==target.storeId||positioned.current===location.key)return
   const card=inventoryRoot.current?.querySelector<HTMLElement>('[data-preparation-target="true"]')
   if(!card)return
   const frame=requestAnimationFrame(()=>{
     positioned.current=location.key
     card.scrollIntoView({block:'start',behavior:'instant'})
   })
   return()=>cancelAnimationFrame(frame)
 },[targetActive,target,ready,store,location.key])
 async function save(){
   if(!editing||busy)return
   const root=inventoryRoot.current
   const layout={height:root?.getBoundingClientRect().height??0,cardHeights:Object.fromEntries(Array.from(root?.querySelectorAll<HTMLElement>('[data-inventory-card]')??[]).map(card=>[card.dataset.inventoryCard!,card.getBoundingClientRect().height]))}
   setBusy(true);setError('')
   try{
     await request('/api/admin/inventory/'+encodeURIComponent(editing.inventoryId),{method:'PATCH',token:await auth.token(),key:actionKey(),body:{status:state,reason:reason.trim()||'門市整備：'+states[state]}})
     // Keep the existing cards mounted while reloading, so closing the dialog cannot collapse the page.
     setContinuation({context,rows:displayed,...layout,inventoryId:editing.inventoryId,message:editing.name+'：已更新為'+states[state]})
     setEditing(null);data.reload()
   }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 function clearPreparationMessage(){
   if(!continuing?.message)return
   const root=inventoryRoot.current
   // Dismiss only the success text; retain the current height and reload/error recovery state.
   const height=Math.max(continuing.height,root?.getBoundingClientRect().height??0)
   const cardHeights={...continuing.cardHeights}
   root?.querySelectorAll<HTMLElement>('[data-inventory-card]').forEach(card=>{const id=card.dataset.inventoryCard!;cardHeights[id]=Math.max(cardHeights[id]??0,card.getBoundingClientRect().height)})
   setContinuation(previous=>previous?.context===context?{...previous,message:'',height,cardHeights}:previous)
 }
 function open(row:Unit,units:Unit[]=[row]){setEditingUnits(units);setEditing(row);setState(row.status==='AVAILABLE'?'CLEANING':'AVAILABLE');setReason('');setError('')}
 return <div ref={inventoryRoot} style={{minHeight:continuing?.height}} className="space-y-6"><h2 className="font-serif text-2xl">實體庫存｜{store==='store-tokyo-asakusa'?'東京・淺草':'京都・祇園'}</h2><div className="grid gap-4 sm:grid-cols-2"><Field label="目前門市"><div role="group" aria-label="切換庫存門市" className="flex flex-wrap gap-2">{[['store-tokyo-asakusa','東京・淺草'],['store-kyoto-gion','京都・祇園']].map(([id,label])=><Button key={id} type="button" aria-pressed={store===id} variant={store===id?'primary':'secondary'} disabled={busy||checkBusy} onClick={()=>{setTargetActive(false);setStore(id);setContinuation(null);setEditing(null);setEditingUnits([]);setError('')}}>{label}</Button>)}</div></Field><Field label="查詢日期（日本時間）"><fieldset disabled={checkBusy}><InventoryCalendar value={day} onChange={value=>{setTargetActive(false);setContinuation(null);setDay(value)}}/></fieldset></Field></div>
 <p className="text-sm">{store==='store-tokyo-asakusa'?'東京・淺草':'京都・祇園'} · {day}（日本時間）</p>
 <InventoryAlerts key={store} store={store} inventoryDay={day} onBusyChange={setCheckBusy} onManualRefresh={clearPreparationMessage}/>
 {data.loading&&!continuing?<Loading/>:data.error&&!continuing?<Notice tone="error">{data.error}<Button onClick={data.reload}>重試</Button></Notice>:<>
 <Panel><div className="grid grid-cols-2 gap-4 sm:grid-cols-4">{[['總件數',rows.length],[day+' 可預約',rows.filter(r=>r.availability==='AVAILABLE').length],[day+' 預約',dailyBookingCount(rows,day)],['目前整備中',rows.filter(r=>['CLEANING','MAINTENANCE'].includes(r.status)).length]].map(([label,n])=><p key={label} className="text-sm">{label}<strong className="mt-2 block text-2xl">{n} 件</strong></p>)}</div>
 {rows.some(r=>r.reservations.length>0||reservationIds(r,day).length>0)&&<details className="mt-5 border-t border-line pt-4"><summary className="cursor-pointer text-sm">查看 {day} 預約</summary><div className="mt-3 space-y-3">{groups.filter(g=>g.units.some(r=>r.reservations.length>0||reservationIds(r,day).length>0)).map(g=><div key={g.key} className="text-sm"><p>{g.units[0].name}</p><DateReservation row={g.units[0]} units={g.units} day={day}/></div>)}</div></details>}</Panel>
 <input aria-label="搜尋庫存商品" placeholder="搜尋商品名稱或庫存編號" className={inputClass} value={keyword} onChange={e=>{setTargetActive(false);setContinuation(null);setKeyword(e.target.value)}}/>
 {ready&&rows.length===0&&<Notice>這間門市目前沒有現行商品庫存。</Notice>}
 {['FEMALE','BELT','MALE'].map(group=>{
 const items=groups.filter(g=>g.units.some(r=>(r.kind==='BELT'?'BELT':r.gender)===group&&[r.name,r.inventoryId].join(' ').toLowerCase().includes(keyword.toLowerCase())))
 return <section key={group+store} aria-label={group==='MALE'?'男生和服':group==='FEMALE'?'女生和服':'女生腰帶'}>
 <h3 className="font-serif text-xl">{group==='MALE'?'男生和服':group==='FEMALE'?'女生和服':'女生腰帶'}｜{items.length} 款<span className="ml-3 font-sans text-sm text-muted">共 {items.reduce((n,g)=>n+g.units.length,0)} 件</span></h3>
 <div className="mt-4 space-y-3">{items.map(g=>{
 const row=g.units[0];const units=g.units;const pendingUnit=units.find(isTarget)
 const affectedBookings=[...new Map(units.filter(u=>u.status!=='CLEANING').flatMap(u=>u.affectedBookings??[]).map(a=>[a.bookingNo,a])).values()]
 const expanded=expandedRecords[g.key]??units.some(unit=>recordId===unit.inventoryId)
 const historyId='inventory-history-'+row.inventoryId
 return <article key={row.inventoryId} aria-label={row.name} data-inventory-card={row.inventoryId} data-preparation-target={!!pendingUnit} title={pendingUnit?'本次歸還待整備':undefined} style={{scrollMarginTop:'7rem',minHeight:continuing?.cardHeights[row.inventoryId]}} className={`border border-line bg-white/20 p-4 sm:p-5${pendingUnit?' ring-2 ring-forest':''}`}>
 <div className={`inventory-product flex items-start gap-4 sm:gap-5${row.imageUrl ? '' : ' inventory-product-no-image'}`}>
 {row.imageUrl&&<img src={row.imageUrl} alt={row.name} className="h-32 w-20 shrink-0 bg-wash object-contain sm:h-40 sm:w-28"/>}
 <div className="inventory-content grid min-w-0 flex-1 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(210px,1fr)_auto] xl:items-center">
 <div className="inventory-summary min-w-0"><div className="inventory-heading"><h4 className="font-serif text-lg">{row.name}</h4><DateReservation row={row} units={units} day={day}/></div><p className="inventory-note mt-4 text-xs text-muted">{day} 可預約：目前可用，且該日期未被預約或暫留的件數。其餘數量為衣服目前的實際狀態。</p></div>
 <dl className="inventory-counts grid grid-cols-2 gap-x-3 gap-y-3 text-xs sm:text-sm">{[['總件數',units.length],[day+' 可預約',units.filter(u=>u.availability==='AVAILABLE').length],['目前借出中',units.filter(u=>u.status==='RENTED').length],['目前清潔中',units.filter(u=>u.status==='CLEANING').length],['目前維修中',units.filter(u=>u.status==='MAINTENANCE').length],...(units.some(u=>u.status==='INACTIVE')?[['停用',units.filter(u=>u.status==='INACTIVE').length]]:[])].map(([label,count])=><div key={label} className="flex items-center justify-between gap-2 border-b border-line pb-2"><dt>{label}</dt><dd className="font-medium">{count}</dd></div>)}</dl>
 <div className="inventory-operations">{units.some(u=>u.rentals.some(r=>r.overdue))&&<p role="status" className="mb-3 text-sm">逾期未歸還：請聯絡客人並核對後續預約。</p>}{affectedBookings.length>0&&<div role="status" className="mb-3 text-sm"><p>目前實物不可用，以下預約需確認換件或聯絡客人：</p>{affectedBookings.map(a=><p key={a.bookingNo}>{a.date} · {booking(a.bookingNo)}</p>)}</div>}<div className="inventory-actions flex flex-wrap gap-2"><Button className="px-3 sm:px-4" disabled={refreshing||!!data.error||units.every(u=>u.status==='RENTED')} onClick={()=>open(pendingUnit??units.find(u=>u.status!=='RENTED')??row,units)}>整備處理</Button><Button className="px-3 sm:px-4" aria-expanded={expanded} aria-controls={historyId} onClick={()=>{setContinuation(null);setExpandedRecords(previous=>({...previous,[g.key]:!expanded}))}} disabled={refreshing||!!data.error}>{expanded?'收起紀錄':'查看紀錄'}</Button></div>{continuing&&(continuing.message||refreshing||data.error)&&units.some(u=>u.inventoryId===continuing.inventoryId)&&<div className="mt-2 text-sm">{continuing.message&&<p role="status" className="text-forest">{continuing.message}</p>}{refreshing&&<p role="status">正在更新庫存資料…</p>}{data.error&&<Notice tone="error">狀態已更新，但庫存資料讀取失敗。{data.error}<Button onClick={data.reload}>重新載入庫存</Button></Notice>}</div>}{units.every(u=>u.status==='RENTED')&&<p className="mt-2 text-xs">請先在出借與歸還登記歸還。</p>}</div>
 </div></div>
 <div id={historyId} hidden={!expanded} className="mt-4 border-t border-line pt-4">{units.map(row=><div key={row.inventoryId} className="mt-4 space-y-4 text-xs leading-7"><p className="break-all">{row.storeName} · 庫存編號：{row.inventoryId}</p><div><h5 className="font-medium">{day} 預約</h5><DateReservation row={row} day={day}/>{row.allocations.filter(a=>a.date===day&&a.released).map((a,i)=><p key={i}>{booking(a.bookingNo)} · {inventoryRecordStatus(a.status)}</p>)}<details className="mt-3"><summary className="cursor-pointer">所有日期紀錄</summary>{row.allocations.length?row.allocations.map((a,i)=><p key={i}>{a.date} · {booking(a.bookingNo)} · {inventoryRecordStatus(a.status)}</p>):<p>尚無預約分配紀錄。</p>}</details></div><div><h5 className="font-medium">出借與歸還紀錄（日本時間）</h5>{row.rentals.length?row.rentals.map(r=><p key={r.id}>{booking(r.bookingNo)} · {time(r.startedAt)} 出借 · {r.returnedAt?time(r.returnedAt)+' 歸還':r.overdue?'逾期未歸還':'尚未歸還'}</p>):<p>尚無出借紀錄。</p>}</div><div><h5 className="font-medium">整備紀錄（日本時間）</h5>{row.audits.filter(a=>a.action==='INVENTORY_STATE').length?row.audits.filter(a=>a.action==='INVENTORY_STATE').map((a,i)=><p key={i}>{time(a.createdAt)} · {states[a.details.old??'']??a.details.old} → {states[a.details.new??'']??a.details.new} · {a.details.reason}</p>):<p>尚無整備紀錄。</p>}</div></div>)}</div></article>})}</div></section>})}</>}
 <Modal title="整備處理" preventScrollOnClose open={!!editing} onClose={()=>{if(!busy)setEditing(null)}}>{editing&&<form className="space-y-5" onSubmit={e=>{e.preventDefault();void save()}}><div className="flex gap-4">{editing.imageUrl&&<img src={editing.imageUrl} alt={editing.name} className="h-32 w-24 object-contain"/>}<div><p>{editing.name}</p><p className="mt-2 text-sm">{editing.storeName}</p><p className="mt-2 text-sm">目前狀態：{states[editing.status]}</p></div></div><Field label="選擇單件衣服"><Select value={editing.inventoryId} disabled={busy} onChange={e=>open(editingUnits.find(u=>u.inventoryId===e.target.value)!,editingUnits)}>{editingUnits.map(u=><option key={u.inventoryId} value={u.inventoryId} disabled={u.status==='RENTED'}>{u.inventoryId} · {states[u.status]}</option>)}</Select></Field><Field label="處理方式"><Select value={state} disabled={busy} onChange={e=>setState(e.target.value)}>{Object.entries(states).filter(([s])=>s!=='RENTED').map(([s,label])=><option key={s} value={s}>{s==='AVAILABLE'?'整備完成，恢復可用':label}</option>)}</Select></Field><Field label={state==='AVAILABLE'?"備註（選填）":"整備原因（必填）"}><input required={state!=='AVAILABLE'} className={inputClass} maxLength={500} disabled={busy} value={reason} onChange={e=>setReason(e.target.value)}/></Field>{error&&<div role="alert"><Notice tone="error">{error}</Notice></div>}<Button type="submit" disabled={busy||state===editing.status||(state!=='AVAILABLE'&&!reason.trim())}>{busy?'處理中…':'確認更新狀態'}</Button></form>}</Modal></div>
}
