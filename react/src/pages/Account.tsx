import { MemberAccessNotice } from '../components/MemberAccessNotice'
import { canArchiveBooking } from '../lib/bookingArchive'
import { tryOnReturnPath } from '../lib/tryOnReturn'
import { formatBookingTime } from '../lib/bookingTime'
import { TicketCode } from '../components/TicketCode'
import { canUseTicket } from '../lib/ticketEligibility'
import { aiImageNotice } from '../components/TryOnPhotoGuidance'
import { useTranslation, displayLocale } from '../lib/i18n'
import { useEffect, useState } from 'react'
import { Link, NavLink, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { BookingReturn } from '../components/BookingReturn'
import { useBookingJourney } from '../lib/useBookingJourney'
import QRCode from 'qrcode'
import { BookingTransactions, bookingStatus, type TransactionSummary } from '../components/BookingTransactions'
import { ArrowRight, Copy, Heart, Ticket, Trash2 } from 'lucide-react'
import { Button, ButtonLink, Check, Container, Empty, Field, Loading, Modal, Notice, PageHeading, Panel, inputClass } from '../components/ui'
import { apiConfigured, actionKey, request, unwrap } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useBackend, usePrivateResource } from '../lib/hooks'
import { SavedLookDetails } from '../components/SavedLookDetails'
import { savedLookBookingPath, type SavedLook } from '../lib/savedLooks'
import { money, paymentLabel } from '../lib/domain'

type BookingRecord=TransactionSummary & {memberArchived?:boolean;bookingNo:string;status:string;paymentStatus?:string;ticketEligible?:boolean;storeName?:string;date?:string;startTime?:string;total?:number;guests?:{name?:string;role?:string;kimonoName?:string;beltName?:string}[]}

export function MemberNotice(){
  const t = useTranslation()
const auth=useAuth();const backend=useBackend();if(!backend.capabilities.account&&!(location.pathname.startsWith('/bookings')&&backend.capabilities.booking))return <Notice>{t("目前可使用會員登入、信箱驗證與我的預約；收藏、AI 與帳戶進階管理尚未啟用。")}</Notice>;return !auth.user?<Notice>{t("此區只提供本人資料，必須登入會員。請")} <Link to={'/login?returnTo='+encodeURIComponent(location.pathname+location.search)} className="underline"> {t("登入會員")}</Link>。</Notice>:!auth.user.emailVerified?<MemberAccessNotice feature="使用會員功能"/>:null}
export function AccountNav(){
  const t = useTranslation()
const {onward}=useBookingJourney();const [params]=useSearchParams();const previewReturn=params.get('tryOnReturn');return <nav aria-label={t("會員功能")} className="mb-8 flex flex-wrap gap-2 border-b border-line pb-5">{t([['帳號','/account'],['我的預約','/bookings'],['造型收藏','/looks'],['生成圖','/account/generations'],['AI 小幫手','/account/mcp']].map(([label,to])=><NavLink key={to} end to={onward(previewReturn?to+'?'+new URLSearchParams({tryOnReturn:previewReturn}):to)} className={({isActive})=>`min-h-11 px-4 py-3 text-xs ${isActive?'bg-forest text-white':'border border-line hover:bg-wash'}`}>{t(label)}</NavLink>))}</nav>}
export function Looks(){
  const t = useTranslation()
const auth=useAuth();return <LookCollection key={auth.user?.uid??'guest'}/>}
function LookCollection(){
  const t = useTranslation()

 const {returnTo,onward}=useBookingJourney()
 const auth=useAuth();const navigate=useNavigate();const backend=useBackend();const data=usePrivateResource<SavedLook[]>('/api/looks',[])
 const[selected,setSelected]=useState<string[]>([]);const[message,setMessage]=useState('');const[remove,setRemove]=useState<SavedLook|null>(null);const[busy,setBusy]=useState(false)
 useEffect(()=>{const refresh=()=>data.reload();window.addEventListener('focus',refresh);const timer=setInterval(()=>{if(document.visibilityState==='visible')refresh()},30000);return()=>{window.removeEventListener('focus',refresh);clearInterval(timer)}},[])
 const selectedIds=selected.filter(id=>data.data.some(look=>look.id===id))
 function toggle(id:string){setSelected(previous=>{const valid=previous.filter(id=>data.data.some(look=>look.id===id));if(valid.includes(id))return valid.filter(x=>x!==id);if(valid.length>=3){setMessage('最多比較 3 個造型。');return valid};setMessage('');return [...valid,id]})}
 async function cancel(){if(!remove||busy)return;setBusy(true);try{await request('/api/looks/'+encodeURIComponent(remove.id),{method:'DELETE',token:await auth.token()});setSelected(ids=>ids.filter(id=>id!==remove.id));setRemove(null);data.reload();setMessage('已取消收藏，原圖與生成圖均未刪除。')}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
 return <Container><PageHeading eyebrow="YOUR SAVED LOOKS" title={t("我的造型收藏")} description={t("保存喜歡的和服，也保存期待。沒有生成圖片也能收藏；圖片到期不會刪除搭配。")}/><AccountNav/><MemberNotice/>
 {t(!backend.capabilities.looks&&<Notice>{t("收藏服務目前無法使用，請稍後重新整理。")}</Notice>)}
 <Button className="mb-5" disabled={busy||!backend.capabilities.looks} onClick={data.reload}>{t("更新收藏")}</Button>
 {t(data.loading&&!data.data.length?<Loading/>:data.error?<Notice tone="error">{t(data.error)}</Notice>:!data.data.length?<><Empty><Heart size={26} className="mx-auto mb-4"/>{t("目前沒有造型收藏。")}</Empty>{t(!returnTo&&<div className="mt-5 flex justify-center"><ButtonLink to="/plans">{t("探索和服方案")}</ButtonLink></div>)}</>:<>
 <div className="mb-6 flex flex-wrap items-center justify-between gap-4"><p className="text-sm">{t("已選")} {t(selectedIds.length)} {t("/ 3 個造型")}</p><Button disabled={selectedIds.length<2} onClick={()=>navigate(onward('/looks/compare?'+new URLSearchParams({ids:selectedIds.join(',')})))}>{t("比較所選造型")} <ArrowRight size={15}/></Button></div>
 <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">{t(data.data.map(look=><Panel key={look.id} className="flex h-full min-w-0 flex-col"><Check checked={selectedIds.includes(look.id)} onChange={()=>toggle(look.id)}>{t("選取")} {t(look.name)}</Check><SavedLookDetails look={look}/><div className="mt-auto flex flex-wrap items-stretch gap-3 pt-5">{t(look.available&&<ButtonLink primary state={{freshBooking:true}} to={savedLookBookingPath(look)}>{t("以此造型預約")}</ButtonLink>)}<Button onClick={()=>setRemove(look)} aria-label={t('取消收藏 '+look.name)}><Trash2 size={15}/></Button></div></Panel>))}</div></>)}
 <p className="mt-5 text-xs leading-7 text-muted">{t("收藏依會員帳號保存，換裝置登入同一帳號即可讀取；其他裝置的變更會在重新整理或切回頁面時更新。收藏與比較不保留庫存，正式總價以預約報價為準。")}</p>
 {t(returnTo&&<div className="mt-5 flex justify-center"><BookingReturn to={returnTo}/></div>)}{t(message&&<Notice>{t(message)}</Notice>)}<Modal title={t("取消這個造型收藏？")} open={!!remove} onClose={()=>!busy&&setRemove(null)}><p className="text-sm leading-8">{t("只取消收藏，不刪除本人照片或生成圖片，並會同步其他裝置。")}</p><Button className="mt-6" disabled={busy} onClick={cancel}>{t("確認取消收藏")}</Button></Modal></Container>
}

export function Compare(){
  const t = useTranslation()
const auth=useAuth();return <LookComparison key={auth.user?.uid??'guest'}/>}
function LookComparison(){
  const t = useTranslation()

 const[params]=useSearchParams();const ids=(params.get('ids')??'').split(',').filter(Boolean);const auth=useAuth();const backend=useBackend();const {onward}=useBookingJourney()
 const[result,setResult]=useState<{items:SavedLook[];message:string}|null>(null);const[error,setError]=useState('');const[version,setVersion]=useState(0)
 const valid=ids.length>=2&&ids.length<=3&&new Set(ids).size===ids.length
 useEffect(()=>{let active=true;setResult(null);setError('');if(!valid||!auth.user?.emailVerified||!backend.capabilities.looks)return;auth.token().then(token=>request<{items:SavedLook[];message:string}>('/api/plans/compare',{method:'POST',token,body:{lookIds:ids}})).then(data=>{if(active)setResult(unwrap(data))}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[params.toString(),auth.user?.uid,auth.sessionVersion,backend.capabilities.looks,version])
 useEffect(()=>{const refresh=()=>setVersion(v=>v+1);window.addEventListener('focus',refresh);return()=>window.removeEventListener('focus',refresh)},[])
 return <Container><PageHeading eyebrow="SIDE BY SIDE" title={t("和服造型比較")} description={t("比較 2～3 份本人收藏，顯示目前方案、女生腰帶與整體價格，男生無配件。")}/><MemberNotice/>
 {t(!valid?<Notice>{t("請從收藏選擇 2～3 個不同造型後比較。")}</Notice>:!backend.capabilities.looks?<Notice>{t("收藏比較服務目前無法使用。")}</Notice>:error?<Notice tone="error">{t(error)}<button className="ml-3 underline" onClick={()=>setVersion(v=>v+1)}>{t("重新讀取")}</button></Notice>:result?<><p className="mb-6 text-xs leading-7 text-muted">{t(result.message)}</p><div className={`grid gap-5 ${result.items.length===2?'md:grid-cols-2':'md:grid-cols-3'}`}>{t(result.items.map(item=><Panel key={item.id} className="flex h-full min-w-0 flex-col"><SavedLookDetails look={item}/>{t(item.available&&<div className="mt-auto pt-5"><ButtonLink primary state={{freshBooking:true}} to={savedLookBookingPath(item)}>{t("以此造型預約")}</ButtonLink></div>)}</Panel>))}</div></>:<Loading/>)}
 <div className="mt-6"><ButtonLink to={onward('/looks')}>{t("返回收藏")}</ButtonLink></div></Container>
}

function BookingArchiveControl({booking,onSaved}:{booking:BookingRecord;onSaved:(archived:boolean)=>void}){
 const t=useTranslation();const auth=useAuth();const backend=useBackend();const[busy,setBusy]=useState(false);const[error,setError]=useState('')
 if(!booking.memberArchived&&!canArchiveBooking(booking.status))return null
 async function update(){if(busy)return;setBusy(true);setError('');try{const result=unwrap(await request<{memberArchived:boolean}>('/api/bookings/'+encodeURIComponent(booking.bookingNo)+'/archive',{method:'POST',token:await auth.token(),body:{archived:!booking.memberArchived}}));onSaved(result.memberArchived)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 return <div><Button disabled={busy||!backend.capabilities.booking} onClick={update} aria-label={t(booking.memberArchived?'還原預約':'封存預約')+' '+booking.bookingNo}>{t(busy?'提交中…':booking.memberArchived?'還原預約':'封存預約')}</Button>{error&&<Notice tone="error">{t(error)}</Notice>}</div>
}

export function Bookings(){
 const t=useTranslation();const {onward}=useBookingJourney();const data=usePrivateResource<BookingRecord[]>('/api/bookings',[]);const orders=usePrivateResource<(TransactionSummary&{orderNo:string;bookingNo?:string|null;message?:string})[]>('/api/orders',[])
 const[archivedView,setArchivedView]=useState(false);const[message,setMessage]=useState('')
 const visible=data.data.filter(b=>b.status!=='PAYMENT_PENDING'&&!!b.memberArchived===archivedView)
 const saved=(archived:boolean)=>{setMessage(archived?'預約已封存，可從「已封存」查看或還原。':'預約已還原至目前預約清單。');data.reload()}
 return <Container><PageHeading eyebrow="YOUR RESERVATIONS" title={t("我的預約")} description={t("查看旅程、付款狀態與指定門市票券。")}/><AccountNav/><MemberNotice/>
 <div className="mb-5 flex flex-wrap gap-3"><Button aria-pressed={!archivedView} onClick={()=>{setArchivedView(false);setMessage('')}}>{t('目前預約')}</Button><Button aria-pressed={archivedView} onClick={()=>{setArchivedView(true);setMessage('')}}>{t('已封存')} ({data.data.filter(b=>b.memberArchived).length})</Button></div>
 {message&&<Notice tone="success">{t(message)}</Notice>}
 {t(!archivedView&&orders.error&&<Notice tone="error">{t(orders.error)}</Notice>)}{t(!archivedView&&orders.data.filter(o=>!o.bookingNo&&(!!o.refunds?.length||o.paymentStatus==='REFUND_REQUIRED')).map(o=><Panel key={o.orderNo} className="mb-4"><p className="break-all text-sm">{t("付款訂單：")}{t(o.orderNo)}</p><p className="mt-3 text-sm">{t(o.message)}</p><BookingTransactions value={o}/></Panel>))}
 {t(data.loading?<Loading/>:data.error?<Notice tone="error">{t(data.error)}</Notice>:!visible.length?<Empty><Ticket size={26} className="mx-auto mb-4"/>{t(archivedView?'目前沒有已封存的預約。':'目前沒有預約紀錄。')}</Empty>:<div className="space-y-4">{t(visible.map(b=><div key={b.bookingNo} className="flex flex-wrap items-center justify-between gap-4 border border-line p-6"><Link to={onward('/bookings/'+b.bookingNo)} className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-4"><div><p className="font-serif text-lg">{t(b.storeName??'和服體驗預約')}</p><p className="mt-3 text-xs text-muted">{t(b.bookingNo)} · {formatBookingTime(b.startTime??b.date,t('預約時間'))}</p></div><span className="text-xs">{t(bookingStatus(b.status,b))}{t(b.paymentStatus&&<> · {t(paymentLabel(b.paymentStatus,b))}</>)} →</span></Link><BookingArchiveControl booking={b} onSaved={saved}/></div>))}</div>)}</Container>
}

export function BookingDetail(){
  const t = useTranslation()

 const [ticketParams,setTicketParams]=useSearchParams()
 const backend=useBackend()
 const{bookingNo}=useParams();const auth=useAuth();const booking=usePrivateResource<BookingRecord|null>('/api/bookings/'+bookingNo,null);const[voucher,setVoucher]=useState<{qrPayload:string;qrExpiresAt:string;redemptionCode?:string;codeExpiresAt?:string;checkInDeadline:string;status:string}|null>(null);const[qr,setQr]=useState('');const[showTicket,setShowTicket]=useState(false);const[cancel,setCancel]=useState<{amount:number;currency:string}|null>(null);const[message,setMessage]=useState('');const[busy,setBusy]=useState(false)
 useEffect(()=>{if(ticketParams.get('ticket')==='1'&&auth.user&&canUseTicket(booking.data))setShowTicket(true)},[ticketParams,auth.user?.uid,booking.data?.status,booking.data?.ticketEligible])
 useEffect(()=>{if(!showTicket||!auth.user||!canUseTicket(booking.data)){setQr('');setVoucher(null);return}let active=true;let timer:ReturnType<typeof setTimeout>;const load=async()=>{if(active)setQr('');try{const next=unwrap(await request<NonNullable<typeof voucher>>('/api/bookings/'+bookingNo+'/voucher',{token:await auth.token()}));if(!active)return;setVoucher(next);const image=await QRCode.toDataURL(next.qrPayload,{width:320,margin:2});if(active)setQr(image);const delay=Math.max(1000,Math.min(30000,new Date(next.qrExpiresAt).getTime()-Date.now()));timer=setTimeout(load,delay)}catch(e){if(active){setQr('');setVoucher(null);setMessage((e as Error).message)}}};void load();return()=>{active=false;clearTimeout(timer);setQr('');setVoucher(null)}},[showTicket,bookingNo,auth.user?.uid,booking.data?.ticketEligible,booking.data?.status])
 async function quoteCancel(){setBusy(true);try{setCancel(unwrap(await request<{amount:number;currency:string}>('/api/bookings/'+bookingNo+'/cancellation-quote',{token:await auth.token()})))}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
 async function doCancel(){setBusy(true);try{await request('/api/bookings/'+bookingNo+'/cancel',{method:'POST',token:await auth.token(),key:actionKey(),body:{confirmed:true,quotedRefundAmount:cancel?.amount}});setCancel(null);booking.reload();setMessage('已提交取消，退款狀態由後端查核，並不代表已退款完成。')}catch(e){setMessage((e as Error).message);setCancel(null)}finally{setBusy(false)}}
 return <Container><PageHeading eyebrow="BOOKING DETAILS" title={t("預約詳情與到店票券")}/><AccountNav/><MemberNotice/>{t(booking.loading?<Loading/>:booking.error?<Notice tone="error">{t(booking.error)}</Notice>:booking.data?<Panel><dl className="grid gap-5 text-sm sm:grid-cols-2"><div><dt className="text-muted">{t("預約編號")}</dt><dd className="mt-2 break-all">{booking.data.bookingNo}</dd></div><div><dt className="text-muted">{t("狀態")}</dt><dd className="mt-2">{t(bookingStatus(booking.data.status,booking.data))}{t(booking.data.paymentStatus&&<> · {t(paymentLabel(booking.data.paymentStatus,booking.data))}</>)}</dd></div><div><dt className="text-muted">{t("指定門市")}</dt><dd className="mt-2">{t(booking.data.storeName)}</dd></div><div><dt className="text-muted">{t("日本當地時間")}</dt><dd className="mt-2">{formatBookingTime(booking.data.startTime??booking.data.date,t('預約時間'))}</dd></div></dl>{t(booking.data.guests?.map((g,i)=><p key={i} className="mt-4 text-sm">{t("旅客")} {t(i+1)} · {t(g.kimonoName)} {t("· 統一尺寸 ·")} {t(g.role==='MALE'?'無配件':g.beltName??'未加選腰帶')}</p>))}<BookingTransactions value={booking.data}/><div className="mt-4"><Button onClick={booking.reload}>{t("更新付款與退款狀態")}</Button></div>{booking.data.memberArchived&&<Notice>{t('此預約已封存，完整紀錄仍保留。')}</Notice>}<div className="mt-8 flex flex-wrap gap-3"><BookingArchiveControl booking={booking.data} onSaved={archived=>{booking.reload();setMessage(archived?'預約已封存，可從「已封存」查看或還原。':'預約已還原至目前預約清單。')}}/><Button variant="primary" disabled={!backend.capabilities.voucher||!canUseTicket(booking.data)} onClick={()=>setShowTicket(true)}>{t("查看動態票券")}</Button><Button disabled={busy||!backend.capabilities.cancellation||booking.data.status!=='CONFIRMED'} onClick={quoteCancel}>{t(booking.data.status==='CANCELLED'?"已取消預約":"取消預約")}</Button></div></Panel>:<Empty>{t("尚無可顯示的預約資料。")}</Empty>)}{t(message&&<Notice>{t(message)}</Notice>)}<Modal title={t("到店動態票券")} open={showTicket&&canUseTicket(booking.data)} onClose={()=>{setShowTicket(false);const next=new URLSearchParams(ticketParams);next.delete('ticket');setTicketParams(next,{replace:true})}}>{t(canUseTicket(booking.data)&&qr&&voucher&&new Date(voucher.qrExpiresAt).getTime()>Date.now()?<img src={qr} alt={t("會員動態 QR 票券")} className="mx-auto max-w-full"/>:<Notice>{t("正在取得有效票券。過期或無效時不顯示可掃描 QR。")}</Notice>)}<TicketCode code={canUseTicket(booking.data)?voucher?.redemptionCode:undefined} expiresAt={voucher?.codeExpiresAt}/><p className="mt-4 text-center text-xs leading-7 text-muted">{t("每筆一張、每 5 分鐘更新，僅可核銷一次。預約當天皆可於指定門市報到及核銷，以日本時間為準；更新票券不延長日期。")}</p>{t(voucher&&<p className="mt-3 text-center text-xs">{t("報到期限：")}{t(new Date(voucher.checkInDeadline).toLocaleString(displayLocale(),{timeZone:'Asia/Tokyo'}))}{t("（日本時間）")}</p>)}</Modal><Modal title={t("確認取消預約")} open={!!cancel} onClose={()=>!busy&&setCancel(null)}><p className="text-sm leading-8">{t("本次預估退款：")}{t(cancel?money(cancel.amount):'')}{t("。提交時由後端再次計算，金額改變需重新確認；實際退款由授權人員處理。")}</p><Button className="mt-6" disabled={busy} onClick={doCancel}>{t("確認取消預約")}</Button></Modal></Container>
}

export function Account(){
  const t = useTranslation()
const backend=useBackend();const auth=useAuth();const navigate=useNavigate();const[deletion,setDeletion]=useState<{canDelete:boolean;blockers?:string[]}|null>(null);const[confirmed,setConfirmed]=useState(false);const[message,setMessage]=useState('');const[busy,setBusy]=useState(false);const[password,setPassword]=useState('');async function check(){try{setDeletion(unwrap(await request<NonNullable<typeof deletion>>('/api/account/deletion-check',{method:'POST',token:await auth.token()})))}catch(e){setMessage((e as Error).message)}}async function remove(){setBusy(true);try{await auth.reauthenticate(password);const result=unwrap(await request<{status:string;message:string}>('/api/account',{method:'DELETE',token:await auth.token(),body:{confirmed:true}}));setPassword('');setDeletion(null);await auth.logout();if(result.status==='COMPLETED')navigate('/');else setMessage(result.message)}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}return <Container><PageHeading eyebrow="YOUR ACCOUNT" title={t("會員中心")}/><AccountNav/><MemberNotice/>{t(auth.user&&<Panel><h2 className="font-serif text-xl">{t(auth.user.email)}</h2><p className="mt-4 text-sm">{t("Email 狀態：")}{t(auth.user.emailVerified?'已驗證':'尚未驗證')}</p>{t(!auth.user.emailVerified&&<div className="mt-5"><ButtonLink to="/verify-email">{t("完成 Email 驗證")}</ButtonLink></div>)}<div className="mt-8 flex flex-wrap gap-3"><Button onClick={()=>void auth.logout()}>{t("登出")}</Button><ButtonLink to="/reset-password">{t("重設密碼")}</ButtonLink><Button disabled={!backend.capabilities.account} onClick={check}>{t("檢查永久刪帳條件")}</Button></div></Panel>)}{t(message&&<Notice>{t(message)}</Notice>)}<Modal title={t("永久刪除帳號")} open={!!deletion} onClose={()=>{if(!busy){setDeletion(null);setPassword('')}}}>{t(deletion?.canDelete?<><p className="text-sm leading-8">{t("刪除本站帳號與對應資料，立即撤銷 MCP token；本站受管備份最遲 10 天清除；保留不含聯絡資料的刪除識別與時間，避免還原備份時復原帳號。外部 AI 或金流服務的副本不會同步刪除。")}</p><div className="mt-5"><Field label={t("再次輸入登入密碼")}><input type="password" autoComplete="current-password" className={inputClass} value={password} onChange={e=>setPassword(e.target.value)}/></Field><Check checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>{t("我了解影響並確認永久刪除。")}</Check></div><Button disabled={!confirmed||busy||!password} onClick={remove}>{t("確認永久刪除")}</Button></>:<Notice>{t("仍有未結事項，不能刪除。")}{t(deletion?.blockers?.join('；'))}</Notice>)}</Modal></Container>}

export function MCP(){
  const t = useTranslation()
const setupInstruction=t('請保留這台電腦所有既有的 Codex 設定，新增或更新公開 MCP 連線「kinu-tabi-catalog」，使用 Streamable HTTP，網址 https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/catalog/mcp，startup_timeout_sec=25、tool_timeout_sec=70。請確認服務回報版本為 2.0.0。看圖選款不需要會員 token，不要刪除或覆蓋其他連線。完成後提醒我完全關閉再開啟 Codex、建立新對話，並依下載資料夾的 AGENTS.md 使用原六步預約流程。')
async function copySetup(){try{await navigator.clipboard.writeText(setupInstruction);setMessage(t('已複製安裝指令。請用 Codex 開啟解壓後的資料夾，將指令貼入對話送出。'))}catch{setMessage(t('目前無法複製，請開啟下載資料夾中的 README.md，使用其中的安裝指令。'))}}

const backend=useBackend();const auth=useAuth();const metadata=usePrivateResource<{valid?:boolean;expiresAt?:string}>('/api/account/mcp-token',{});const metadataPending=metadata.loading||(!metadata.error&&metadata.data.valid===undefined);const[secret,setSecret]=useState('');const[message,setMessage]=useState('');const[action,setAction]=useState<'create'|'rotate'|'revoke'|null>(null);const[busy,setBusy]=useState(false);useEffect(()=>{setSecret('');setAction(null)},[auth.user?.uid]);async function submit(){setBusy(true);try{if(!auth.user?.emailVerified)throw new Error('請先完成 Email 驗證。');const path='/api/account/mcp-token'+(action==='rotate'?'/rotate':'');const value=unwrap(await request<{token?:string}>(path,{method:action==='revoke'?'DELETE':'POST',token:await auth.token(),body:{confirmed:true}}));setSecret(value.token??'');metadata.reload();setAction(null);setMessage(action==='revoke'?'已撤銷 token。':'新 token 只顯示這一次，請妥善保存。')}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}return <Container><PageHeading eyebrow="CONNECT YOUR AI ASSISTANT" title={t("連接自己的 AI 小幫手")} description={t("KINU TABI 2.0.2：讓小幫手介紹門市與方案、帶你看圖選款。完成六步後，回官網確認資料、取得報價與付款。")}/><AccountNav/><MemberNotice/><div className="group/mcp grid items-start gap-6 md:grid-cols-2 [&:not(:has(details[open]))]:items-stretch">
<Panel className="flex min-w-0 flex-col">
  <h2 className="font-serif text-[21px] font-medium leading-normal">{t('不需 token')}</h2>
  <h3 className="mb-6 mt-2 text-balance font-serif text-[28px] font-medium leading-normal">{t('公開功能下載使用區')}</h3>
  <div className="space-y-3 text-sm leading-8 text-muted">
    <p className="text-ink">{t('僅供查詢與看圖選款')}</p>
    <p>{t('查詢門市、方案、和服、庫存、可預約時段，以及看圖選款。')}</p>
    <p>{t('此連線不會完成預約；正式預約須回官網確認與付款。')}</p>
  </div>
  <div className="mb-6 mt-5">
    <p className="mb-3 text-xs leading-7 text-muted">{t('同一份 2.0.2 套件，也可設定會員連線。')}</p>
    <div className="flex flex-wrap gap-3">
      <a href="/assets/kinu-tabi-plugin.zip?v=2.0.2" download="kinu-tabi-plugin-2.0.2.zip" className="inline-flex min-h-11 items-center justify-center gap-3 rounded-none border border-ink px-6 py-3 text-sm transition-colors hover:bg-ink hover:text-paper">{t('下載小幫手 2.0.2')}</a>
      <Button onClick={copySetup}><Copy size={14}/>{t('複製安裝指令')}</Button>
    </div>
  </div>
  <details className="mt-auto border-t border-line pt-4 group-has-[details[open]]/mcp:mt-0">
    <summary className="min-h-11 cursor-pointer text-sm leading-8">{t('安裝與開始使用')}</summary>
    <div className="mt-4 text-sm leading-8 text-muted">
      <ol className="list-decimal space-y-4 pl-5">
        <li><strong className="font-medium text-ink">{t('下載與開啟')}</strong><p>{t('解壓縮後，用 Codex 開啟 kinu-tabi-codex 資料夾。')}</p></li>
        <li><strong className="font-medium text-ink">{t('設定公開連線')}</strong><p>{t('按「複製安裝指令」，貼入 Codex 對話並送出。此步驟不需 token。')}</p></li>
        <li><strong className="font-medium text-ink">{t('重開並開始查詢')}</strong><p>{t('完全關閉再開啟 Codex，建立新對話，說「幫我查京都和服方案」或「我想看圖選款」。')}</p></li>
      </ol>
      <p className="mt-4">{t('需要將草稿存入本人帳號或使用 AI 試穿時，請接續設定會員連線。')}</p>
    </div>
  </details>
</Panel>
<Panel className="flex min-w-0 flex-col">
  <h2 className="font-serif text-[21px] font-medium leading-normal">{t('需要 token')}</h2>
  <h3 className="mb-6 mt-2 text-balance font-serif text-[28px] font-medium leading-normal">{t('會員功能 token 管理區')}</h3>
  <div className="space-y-3 text-sm leading-8 text-muted">
    <p className="text-ink">{t('啟用外部 AI 的會員功能')}</p>
    <p>{t('存取本人預約草稿、上傳與管理 MCP 照片、生成 AI 試穿及查詢生成額度。')}</p>
    <p>{t('沿用左側 2.0.2 套件，填入本人 token 即可接續設定。')}</p>
  </div>
  <div className="mb-6 mt-5"><MemberAccessNotice feature="建立、重建或撤銷本人 token"/><p className="mt-4 text-xs">{t("狀態：")}{t(!backend.connected||metadataPending?'查詢中…':metadata.error?'查詢失敗':metadata.data.valid?'有效':'尚無有效 token')}</p>{metadata.error&&<Notice tone="error">{t(metadata.error)}<Button className="mt-3" onClick={metadata.reload}>{t('重新查詢 token 狀態')}</Button></Notice>}<div className="mt-5 flex flex-wrap gap-3"><Button disabled={!auth.user||!backend.capabilities.mcp||metadataPending||!!metadata.error||!!metadata.data.valid} onClick={()=>setAction('create')}>{t(metadata.data.valid?'已建立':'首次建立')}</Button><Button disabled={!auth.user||!backend.capabilities.mcp||metadataPending||!!metadata.error} onClick={()=>setAction('rotate')}>{t("重建")}</Button><Button disabled={!auth.user||!backend.capabilities.mcp||metadataPending||!!metadata.error} onClick={()=>setAction('revoke')}>{t("撤銷")}</Button></div>{metadata.data.valid&&!metadataPending&&!metadata.error&&<p className="mt-3 text-xs leading-7 text-muted">{t('已有有效憑證，可使用既有連線。原憑證不會再次顯示；需要更換時才選擇重建。')}</p>}{t(secret&&<div className="mt-5 border border-vermilion/30 p-4"><p className="text-xs">{t("只顯示一次：")}</p><p className="mt-3 break-all font-mono text-xs">{t(secret)}</p><div className="mt-3 flex gap-3"><Button onClick={async()=>{await navigator.clipboard.writeText(secret);setMessage('已複製 token。')}}><Copy size={14}/>{t("複製")}</Button><Button onClick={()=>setSecret('')}>{t("隱藏")}</Button></div></div>)}</div>
  <details className="mt-auto border-t border-line pt-4 group-has-[details[open]]/mcp:mt-0">
    <summary className="min-h-11 cursor-pointer text-sm leading-8">{t('token 設定與使用方法')}</summary>
    <div className="mt-4 break-words text-sm leading-8 text-muted">
      <ol className="list-decimal space-y-4 pl-5">
        <li><strong className="font-medium text-ink">{t('取得本人 token')}</strong><p>{t('尚未建立時，按「首次建立」並確認，再複製 token。完整內容只顯示一次；已有 token 可直接使用，遺失時才選「重建」。')}</p></li>
        <li><strong className="font-medium text-ink">{t('貼入套件的指定位置')}</strong><p>{t('開啟 kinu-tabi-codex/mcp.json，找到：')}</p><p className="my-2 font-medium text-ink">kinu-tabi → headers → Authorization</p><p>{t('把 REPLACE_WITH_YOUR_PRIVATE_TOKEN 換成你的 token，保留 Bearer 和後面的一個空格。')}</p><pre className="my-3 whitespace-pre-wrap break-all bg-wash p-3 text-xs text-ink">{'"Authorization": "Bearer '+t('你的token')+'"'}</pre><p>{t('kinu-tabi-catalog 是公開連線，不用填 token。')}</p></li>
        <li><strong className="font-medium text-ink">{t('安裝／更新並重新載入')}</strong><p>{t('儲存後，依 README 在套件資料夾安裝／更新 Plugin：')}</p><pre className="my-3 whitespace-pre-wrap break-all bg-wash p-3 text-xs text-ink">{'codex plugin marketplace add .\ncodex plugin add kinu-tabi@kinu-tabi-local\npython3 scripts/setup_member.py'}</pre><p>{t('完全關閉再開啟 Codex、建立新對話，先說「檢查會員連線與額度，不要生成圖片」。')}</p></li>
      </ol>
      <p className="mt-4">{t('token 僅存本機，不要貼進聊天或分享已設定的套件。有效期 90 天；重建後舊值立即失效，須更新設定。撤銷會停用會員連線。')}</p>
    </div>
  </details>
</Panel>
</div>
<p className="mt-5 text-xs leading-7 text-muted">{t('官網 AI 試穿使用會員登入，不需建立 MCP token。')}</p>{t(message&&<Notice>{t(message)}</Notice>)}<p className="mt-6 text-xs leading-7 text-muted">{t("MCP 試穿生成每日 3 次，與網站額度分開；查詢與看圖選款不扣生成次數。生成圖於當天日本午夜刪除，不入收藏。外部 agent 可能保存副本，本站無法代為刪除。")}</p><Modal title={t(action==='revoke'?'撤銷 token？':action==='rotate'?'重建 token？':'建立 token？')} open={!!action} onClose={()=>!busy&&setAction(null)}><p className="text-sm leading-8">{t(action==='create'?'新 token 僅回傳一次，用於本人 agent 連線。':'現有 token 將立即失效，已設定的 agent 需重新連接。')}</p><Button disabled={busy} className="mt-6" onClick={submit}>{t("確認")}{t(action==='revoke'?'撤銷':action==='rotate'?'重建':'建立')}</Button></Modal></Container>}

export function Generations(){
  const t = useTranslation()

  const {journey,returnTo,onward}=useBookingJourney()
  const [params]=useSearchParams()
  const previewReturnQuery=new URLSearchParams(params.get('tryOnReturn')??'')
  const tryOnPath=previewReturnQuery.get('plan')?tryOnReturnPath(previewReturnQuery.toString()):journey?'/try-on?plan='+encodeURIComponent(journey.draft.planId):'/try-on'
  const auth=useAuth()
  const data=usePrivateResource<{generationId:string;imageUrl?:string;status:string;expiresAt:string;message?:string;kind?:string}[]>('/api/try-on/generations',[])
  const [remove,setRemove]=useState<string|null>(null)
  const [message,setMessage]=useState('')
  const active=data.data.filter(g=>['QUEUED','PROCESSING'].includes(g.status)).map(g=>g.generationId).join(',')
  useEffect(()=>{const refresh=()=>data.reload();const timer=setInterval(refresh,240000);window.addEventListener('focus',refresh);return()=>{clearInterval(timer);window.removeEventListener('focus',refresh)}},[auth.user?.uid])
  useEffect(()=>{if(!active)return;const timer=setInterval(data.reload,3000);return()=>clearInterval(timer)},[active])
  async function submit(){try{await request('/api/try-on/generations/'+remove,{method:'DELETE',token:await auth.token()});setRemove(null);data.reload()}catch(e){setMessage((e as Error).message)}}
  const labels:Record<string,string>={QUEUED:'等待生成',PROCESSING:'生成中',SUCCEEDED:'生成完成',FAILED:'生成失敗',UNKNOWN:'結果待確認',EXPIRED:'已超過七天保存期限',CANCELLED:'已取消'}
  return <Container><PageHeading eyebrow="YOUR AI IMAGES" title={t("我的生成圖")} description={t("生成完成起保存 7 天。刪除生成圖不會刪除本人原圖。")}/><AccountNav/><MemberNotice/>
    <Button className="mb-5" onClick={data.reload}>{t("重新整理圖片狀態")}</Button>
    {t(data.loading?<Loading/>:data.error?<Notice tone="error">{t(data.error)}</Notice>:!data.data.length?<Empty>{t("目前沒有生成圖片。")}</Empty>:<div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">{t(data.data.map(g=><Panel key={g.generationId}>
      {t(g.imageUrl&&new Date(g.expiresAt).getTime()>Date.now()?<img src={g.imageUrl} alt={t("本人的 AI 生成結果")} className="aspect-[4/5] w-full object-contain"/>:<Empty>{t(labels[g.status]??'暫無可顯示的圖片')}</Empty>)}
      {g.imageUrl&&<p className="mt-2 text-xs leading-6 text-muted">{t(aiImageNotice(g.kind))}</p>}
      <MemberAccessNotice feature="建立、重建或撤銷本人 token"/><p className="mt-4 text-xs">{t("狀態：")}{t(labels[g.status]??g.status)}</p>
      {t(g.message&&<p className="mt-2 text-xs leading-6 text-muted">{t(g.message)}</p>)}
      {t(g.status==='SUCCEEDED'&&<p className="mt-2 text-xs text-muted">{t("保存至")} {t(new Date(g.expiresAt).toLocaleString(displayLocale()))}</p>)}
      <Button className="mt-5" disabled={['UNKNOWN','PROCESSING'].includes(g.status)} onClick={()=>setRemove(g.generationId)}>{t(['QUEUED','PROCESSING'].includes(g.status)?'取消任務':'刪除生成圖')}</Button>
    </Panel>))}</div>)}
    <div className="mt-5 flex flex-wrap justify-center gap-3"><BookingReturn to={returnTo}/><ButtonLink to={onward(tryOnPath)}>{t("前往 AI 試穿")}</ButtonLink></div>{t(message&&<Notice>{t(message)}</Notice>)}
    <Modal title={t("移除這筆生成紀錄？")} open={!!remove} onClose={()=>setRemove(null)}><p className="text-sm leading-8">{t("取消尚未開始的網站任務會釋放暫占額度；生成中或結果待確認時暫不移除。成功圖片刪除後不退回已扣次數，也不刪本人原圖。")}</p><Button className="mt-5" onClick={submit}>{t("確認移除")}</Button></Modal>
  </Container>
}
