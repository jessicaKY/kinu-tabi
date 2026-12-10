import { MemberAccessNotice } from '../components/MemberAccessNotice'
import { saveBookingAuthReturn, takeBookingAuthReturn } from '../lib/bookingAuthReturn'
import { InventoryCalendar } from '../components/InventoryCalendar'
import { useAvailability, availabilityMessage, type BookingWindow, type AvailableSlot as Slot } from '../lib/bookingWindow'
import { availableKimonos, availableBelts, stockMessage, type StockRow } from '../lib/bookingInventory'
import { beginPaymentRedirect, tappayPaymentUrl, type PaymentRedirectPhase } from '../lib/paymentRedirect'
import { restoreMcpDraft, parseBookingHandoff, handoffMatch, handoffStorageKey, resolveBookingHandoff, type BookingHandoff } from '../lib/mcpDraftHandoff'
import { bookingStatus } from '../components/BookingTransactions'
import { useTranslation } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, CheckCircle2, Clock3 } from 'lucide-react'
import { Button, ButtonLink, Check, Container, Field, Loading, Notice, PageHeading, Panel, Select, inputClass } from '../components/ui'
import { applyJourneySelection, preferredBookingStore, changeBookingStore, changeBookingParty, bookingEntryKey, resolveBookingEntry, type BookingDraftCache, freshBooking, journeyLink, readJourney, removeJourney, saveJourney } from '../lib/bookingJourney'
import { BookingQuote } from '../components/BookingQuote'
import { quoteExpired, validateQuote, type Quote } from '../lib/bookingQuote'
import { PaymentFields } from '../components/PaymentFields'
import { useAuth } from '../lib/auth'
import { savedLookParticipants, type SavedLook } from '../lib/savedLooks'
import { actionKey, apiConfigured, ApiError, request, unwrap } from '../lib/api'
import { useBackend, useResource } from '../lib/hooks'
import { reconcileSelection, selectedPlan, selectionFromQuery, selectionQuery, useBelts, useKimonos, usePhotography, usePlans } from '../lib/catalogApi'
import { cities } from '../data/catalog'
import { isPaidBooking, isPending, paymentLabel, paymentExplanation, localDate, money, planCities, secondsLeft, updateParticipant, validateParticipants, type Kimono, type Belt, type Draft, type Order, type Plan } from '../lib/domain'
import { BeltSelection } from './Plans'

type Store={id:string;name:string;city:string}
type Hold={holdId:string;expiresAt:string;serverTime:string;status:string;total?:number;quote?:Quote;draft?:Draft}
const steps=['門市與人數','日期時段','逐人搭配','攝影加值','聯絡資料','摘要確認']
const exampleStores:Store[]=[{id:'example-kyoto',name:'京都門市（示例）',city:'kyoto'},{id:'example-tokyo',name:'東京門市（示例）',city:'tokyo'}]

export function Booking(){
  const t = useTranslation()

 const auth=useAuth();const navigate=useNavigate();const location=useLocation();const[params,setParams]=useSearchParams();const plans=usePlans();const stores=useResource<Store[]>('/api/stores',apiConfigured?[]:exampleStores);const belts=useBelts();const backend=useBackend()
 const [handoff,setHandoff]=useState<{value?:BookingHandoff;error?:string;id:string}>(()=>{
  const id=params.get('handoff')??crypto.randomUUID()
  try{
   const fragment=new URLSearchParams(location.hash.slice(1)).get('kinu')
   const saved=JSON.parse(sessionStorage.getItem(handoffStorageKey(id))??'null')
   if(saved&&saved.expiresAt<=Date.now())sessionStorage.removeItem(handoffStorageKey(id))
   const raw=fragment??(saved?.expiresAt>Date.now()?saved.raw:null)
   return {id,...(raw?{value:parseBookingHandoff(raw)}:{})}
  }catch{return {id,error:'預約帶入資料不完整或格式錯誤，請回對話補齊六步資料。'}}
 })
 const plan=handoff.value?(selectedPlan(plans.data,params.get('plan')??handoff.value.planId)??handoffMatch(plans.data,handoff.value.planId)??plans.data[0]):selectedPlan(plans.data,params.get('plan'))
 const handoffApplied=useRef('')
 useEffect(()=>{
  if(!location.hash.startsWith('#kinu='))return
  if(handoff.value)try{sessionStorage.setItem(handoffStorageKey(handoff.id),JSON.stringify({raw:JSON.stringify(handoff.value),expiresAt:Date.now()+3600000}))}catch{}
  const next=new URLSearchParams(params);if(handoff.value){next.set('handoff',handoff.id);next.set('plan',plan?.id??handoff.value.planId)}
  navigate({pathname:location.pathname,search:'?'+next.toString(),hash:''},{replace:true})
 },[location.hash])
 const entryKey=bookingEntryKey(plan?.id??'',params)
 const [draft,setDraft]=useState<Draft|null>(null);const kimonos=useKimonos(draft?.storeId);const photography=usePhotography(draft?.storeId);const [step,setStep]=useState(0);const[message,setMessage]=useState('');const[busy,setBusy]=useState(false);const[quote,setQuote]=useState<Quote|null>(null);const[hold,setHold]=useState<Hold|null>(null);const[receivedAt,setReceivedAt]=useState(0);const[now,setNow]=useState(Date.now());const[order,setOrder]=useState<Order|null>(null);const[uncertain,setUncertain]=useState(false)
 const [quoteFailed,setQuoteFailed]=useState(false)
 const quoteLock=useRef(false);const holdKey=useRef<string>(actionKey())
 const draftRevision=useRef(0)
 const [lookReady,setLookReady]=useState(false)
 const journeyId=useRef(params.get('bookingReturn')??crypto.randomUUID())
 const [restartNotice,setRestartNotice]=useState('')
 const expired=!!quote&&quoteExpired(quote,now)
 const cacheKey=auth.user?'kinu:draft:'+auth.user.uid:'kinu:guest-selection';const[draftOwner,setDraftOwner]=useState('')
 const authReturnId=useRef(crypto.randomUUID())
 const restoredAuthEntry=useRef<{key:string;entry:BookingDraftCache}|null>(null)
 const form=useRef<HTMLFormElement>(null);const paymentKey=useRef('');const submitLock=useRef(false)
 useEffect(()=>{
  if(!auth.ready||!plan||plans.loading||stores.loading)return
  const people=selectionFromQuery(plan,params)
  const preferredCity=handoff.value?.city??params.get('city');const preferredStore=handoff.value?handoffMatch(stores.data.filter(s=>s.city===preferredCity),handoff.value.storeId):preferredBookingStore(plan,stores.data,preferredCity,params.get('storeId'));const initial:Draft={...freshBooking(plan,auth.user?.email??''),participants:people,...(preferredStore?{storeId:preferredStore.id,city:preferredStore.city}:preferredCity&&planCities(plan).includes(preferredCity)?{city:preferredCity}:{})}
  const authResumeKey=auth.user&&params.get('bookingAuthReturn')?auth.user.uid+':'+params.get('bookingAuthReturn')+':'+entryKey:''
  const authEntry=authResumeKey?(restoredAuthEntry.current?.key===authResumeKey?restoredAuthEntry.current.entry:takeBookingAuthReturn(params.get('bookingAuthReturn'),auth.user!.uid,plan.id,entryKey)):null
  if(authEntry){
   restoredAuthEntry.current={key:authResumeKey,entry:authEntry}
   handoffApplied.current=cacheKey
   draftRevision.current++;setDraft(authEntry.draft);setStep(authEntry.step);setDraftOwner(cacheKey);setLookReady(authEntry.lookLoaded??true);setQuote(null);setHold(null);setOrder(null);setQuoteFailed(false)
   setParams(p=>{const next=new URLSearchParams(p);next.delete('bookingAuthReturn');return next},{replace:true});return
  }
  if(handoff.value&&!params.get('hold')&&!params.get('order')&&!params.get('draftId')){
   handoffApplied.current=''
   setDraft({...initial,date:handoff.value.date,name:handoff.value.name,email:handoff.value.email,phone:handoff.value.phone,participants:handoff.value.participants.map(p=>({...p,kimonoId:'',beltId:null}))});setStep(0);setDraftOwner(cacheKey);setQuote(null);setHold(null);setOrder(null);setLookReady(true);return
  }
  const memberJourney=readJourney(auth.user?.uid??'guest',params.get('bookingReturn'))
  const journey=memberJourney??(auth.user?readJourney('guest',params.get('bookingReturn')):null)
  if(journey&&auth.user&&!memberJourney){try{saveJourney(auth.user.uid,journey);removeJourney('guest',journey.id)}catch{}}
  if(journey&&(journey.draft.planId===plan.id||(params.get('applyLook')==='1'&&journey.selection?.planId===plan.id))){
   const applied=params.get('applyLook')==='1'&&!!journey.selection
   draftRevision.current++
   const returnedDraft=applied?applyJourneySelection(journey,plan):journey.draft
   const returnedStep=applied&&returnedDraft.city!==journey.draft.city?0:journey.step
   setDraft(returnedDraft);setStep(returnedStep);setDraftOwner(cacheKey);setQuote(applied||!backend.capabilities.quote||journey.quote?.currency!=='TWD'?null:journey.quote);setNow(Date.now());setHold(null);setOrder(null);setQuoteFailed(false)
   if(applied){
    setRestartNotice(returnedStep===0?'已更換城市，請重新選擇門市與日期。':'已帶入搭配，請重新確認內容並取得正式報價。')
    const original=new URLSearchParams(params);original.delete('bookingReturn');original.delete('applyLook')
    try{saveJourney(auth.user?.uid??'guest',{...journey,draft:returnedDraft,step:returnedStep,quote:null,selection:undefined,returnTo:'/booking?'+original})}catch{}
   }
   setParams(p=>{const next=new URLSearchParams(p);next.delete('bookingReturn');next.delete('applyLook');return next},{replace:true})
   return
  }
  let restored:BookingDraftCache|null=null
  try{const raw=sessionStorage.getItem(cacheKey)??(auth.user?sessionStorage.getItem('kinu:guest-selection'):null);if(raw){const value=JSON.parse(raw);if(value.draft?.planId===plan.id){validateParticipants(value.draft.participants);restored=value}}}catch{}
  let transferred:Draft|null=null
  if(params.get('from')==='tryon'&&auth.user){try{const value=JSON.parse(sessionStorage.getItem('kinu:transfer:'+auth.user.uid)??'null');if(value?.planId===plan.id){validateParticipants(value.participants);transferred={...initial,participants:value.participants};sessionStorage.removeItem('kinu:transfer:'+auth.user.uid)}}catch{}}
  draftRevision.current++
  const entry=resolveBookingEntry(initial,restored,entryKey,location.state?.freshBooking===true)
  setStep(transferred?0:entry.step);setDraftOwner(cacheKey);setQuote(null);setHold(null);setOrder(null)
  const savedLookId=params.get('lookId')
  setLookReady(!savedLookId||restored?.lookLoaded===true)
  let active=true
  if(savedLookId&&!params.get('hold')&&!params.get('order')&&(location.state?.freshBooking===true||restored?.entryKey!==entryKey||!restored?.lookLoaded)){
   setLookReady(false);setDraft(null)
   if(!auth.user?.emailVerified||!backend.capabilities.looks){setDraft(initial);setMessage('請先登入已驗證會員，並確認收藏服務已連線，再讀取收藏。')}
   else void auth.token().then(token=>request<SavedLook>('/api/looks/'+encodeURIComponent(savedLookId),{token})).then(value=>{
    if(!active)return
    const look=unwrap(value);if(look.planId!==plan.id)throw new Error('收藏與所選方案不符。')
    setDraft({...initial,participants:savedLookParticipants(look)});setLookReady(true);setStep(0);setMessage('已帶入本人收藏，請選擇門市與日期，重新確認庫存及正式報價。')
   }).catch(error=>{if(active){setDraft(initial);setMessage((error as Error).message)}})
  }else setDraft(transferred??entry.draft)
  if(location.state?.freshBooking===true)navigate(location.pathname+location.search,{replace:true,state:null})
  return()=>{active=false}
 },[plan?.id,auth.ready,auth.user?.uid,auth.user?.emailVerified,stores.loading,params.get('lookId'),!!params.get('lookId')&&backend.capabilities.looks])
 useEffect(()=>{if(!draft||draftOwner!==cacheKey||(params.get('lookId')&&!lookReady))return;const safe=auth.user?draft:{...draft,name:'',email:'',phone:'',participants:draft.participants.map(p=>({id:p.id,role:p.role,kimonoId:p.kimonoId,beltId:p.role==='FEMALE'?p.beltId:null}))};try{sessionStorage.setItem(cacheKey,JSON.stringify({draft:safe,step:Math.min(5,step),stepVersion:2,entryKey,lookLoaded:lookReady}))}catch{}},[draft,step,cacheKey,draftOwner,entryKey,lookReady])
 const stockKey=draft?.storeId&&draft.date?draft.storeId+':'+draft.date:''
 const [stock,setStock]=useState<{key:string;rows:StockRow[]|null;loading:boolean}>({key:'',rows:null,loading:false})
 const inventory=stock.key===stockKey?stock.rows:null
 async function readStock(value:Draft):Promise<StockRow[]> {
  const rows=unwrap(await request<StockRow[]>(`/api/stores/${encodeURIComponent(value.storeId)}/inventory?date=${encodeURIComponent(value.date)}`))
  if(!Array.isArray(rows)||rows.some(r=>!['KIMONO','BELT'].includes(r.kind)||typeof (r.resourceId??r.resource_id)!=='string'||!Number.isInteger(r.remainingQuantity??r.remaining_quantity)||(r.remainingQuantity??r.remaining_quantity??-1)<0))throw new Error('庫存回應無效，請稍後重試。')
  return rows
 }
 useEffect(()=>{
  if(!draft||!stockKey||hold||order)return
  let active=true;setStock({key:stockKey,rows:null,loading:true})
  readStock(draft).then(rows=>{if(active)setStock({key:stockKey,rows,loading:false})}).catch(()=>{if(active)setStock({key:stockKey,rows:null,loading:false})})
  return()=>{active=false}
 },[stockKey,!!hold,!!order])
 async function checkStock(value:Draft):Promise<boolean> {
  const key=value.storeId+':'+value.date;const revision=draftRevision.current
  try{
   const rows=await readStock(value)
   if(revision!==draftRevision.current)return false
   setStock({key,rows,loading:false})
   const problem=stockMessage(value.participants,rows,kimonos.data,belts.data,plan)
   if(problem){setStep(2);setMessage(problem);setQuote(null);return false}
   setMessage('');return true
  }catch{
   if(revision===draftRevision.current){setStock({key,rows:null,loading:false});setStep(2);setMessage('當日庫存暫時無法確認，資料已保留，請重試查詢。');setQuote(null)}
   return false
  }
 }
 const bookingWindow=useResource<BookingWindow|null>('/api/booking-window',null)
 const slots=useAvailability(draft?.storeId&&draft.date?`/api/stores/${draft.storeId}/availability?from=${draft.date}&to=${draft.date}&partySize=${draft.participants.length}`:'/api/stores/none/availability',!!draft?.storeId&&!!draft?.date)
 useEffect(()=>{
  if(handoff.error){setMessage(handoff.error);return}
  if(!handoff.value||!plan||draftOwner!==cacheKey||plans.loading||stores.loading||belts.loading||params.get('hold')||params.get('order')||params.get('draftId')||handoffApplied.current===cacheKey)return
  if(stores.error||belts.error){setMessage('帶入資料已保留，正在等待網站查核選項；請稍後重新載入。');return}
  let active=true
  const p=handoff.value;const store=handoffMatch(stores.data.filter(s=>s.city===p.city),p.storeId)
  const revision=draftRevision.current
  Promise.all([
   request<Kimono[]>('/api/kimonos'+(store?'?storeId='+encodeURIComponent(store.id):'')),
   store?request<Slot[]>(`/api/stores/${encodeURIComponent(store.id)}/availability?from=${encodeURIComponent(p.date)}&to=${encodeURIComponent(p.date)}&partySize=${p.participants.length}`):Promise.resolve([]),
   store?readStock({...draft!,storeId:store.id,date:p.date}).catch(()=>null):Promise.resolve(null),
  ]).then(([garments,times,rows])=>{
   if(!active||revision!==draftRevision.current)return
   const result=resolveBookingHandoff(p,plan,stores.data,unwrap(garments),belts.data,unwrap(times),localDate(),rows)
   if(store)setStock({key:store.id+':'+p.date,rows,loading:false})
   handoffApplied.current=cacheKey;draftRevision.current++;setDraft(result.draft);setStep(result.step);setMessage(result.message);setQuote(null);setQuoteFailed(false)
  }).catch(()=>{if(active)setMessage('完整帶入資料已保留，網站暫時無法查核選項，請稍後重新載入。')})
  return()=>{active=false}
 },[handoff,plan?.id,draftOwner,cacheKey,auth.user?.emailVerified,plans.loading,stores.loading,belts.loading,stores.error,belts.error])
 useEffect(()=>{if(!draft||!plan||(handoff.value&&handoffApplied.current!==cacheKey)||kimonos.loading||belts.loading||kimonos.error||belts.error)return;const next=reconcileSelection(draft.participants,plan,kimonos.data,belts.data);if(next!==draft.participants)change({participants:next})},[draft?.participants,plan,kimonos.data,belts.data,kimonos.loading,belts.loading])
 function change(patch:Partial<Draft>){setRestartNotice('');draftRevision.current++;setDraft(d=>d?{...d,...patch}:d);setQuote(null);setQuoteFailed(false);setMessage('')}
 useEffect(()=>{if(!hold&&!quote)return;setNow(Date.now());const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[hold?.holdId,quote?.expiresAt])
 const remaining=hold?secondsLeft(hold.expiresAt,hold.serverTime,receivedAt,now):0
 const [redirectPhase,setRedirectPhase]=useState<PaymentRedirectPhase>('checking')
 const [redirectRetry,setRedirectRetry]=useState(0)
 const retryRedirect=useRef(false)
 const attemptedRedirects=useRef(new Set<string>())
 const returnedFromPayment=params.has('rec_trade_id')||params.has('bank_transaction_id')||params.has('status')
 useEffect(()=>{
  if(!order)return
  const retry=retryRedirect.current;retryRedirect.current=false
  return beginPaymentRedirect(order,returnedFromPayment,retry,{
   attempted:no=>{try{return attemptedRedirects.current.has(no)||sessionStorage.getItem('kinu:payment-redirect:'+no)==='attempted'}catch{return attemptedRedirects.current.has(no)}},
   recordAttempt:no=>{attemptedRedirects.current.add(no);try{sessionStorage.setItem('kinu:payment-redirect:'+no,'attempted')}catch{}},
   navigate:target=>window.location.assign(target),
   schedule:callback=>{
    const started=Date.now()
    const check=()=>{if(!document.hidden&&Date.now()-started>=6000)callback()}
    const timer=setTimeout(check,6000)
    const back=(event:PageTransitionEvent)=>{if(event.persisted)callback()}
    window.addEventListener('pageshow',back);document.addEventListener('visibilitychange',check)
    return()=>{clearTimeout(timer);window.removeEventListener('pageshow',back);document.removeEventListener('visibilitychange',check)}
   },
  },setRedirectPhase)
 },[order?.orderNo,order?.paymentStatus,order?.paymentUrl,returnedFromPayment,redirectRetry])

 useEffect(()=>{
  const holdId=params.get('hold');if(!holdId||!auth.user||!backend.capabilities.inventoryHold||!draft||draftOwner!==cacheKey)return
  let active=true;auth.token().then(token=>request<Hold|{data:Hold}>('/api/availability/holds/'+holdId,{token})).then(payload=>{if(active){const value=unwrap(payload);if(!Number.isFinite(Date.parse(value.expiresAt))||!Number.isFinite(Date.parse(value.serverTime)))throw new Error('暫留時間資料無效，已停止付款。');setHold(value);if(value.draft)setDraft(value.draft);setQuote(value.quote?.currency==='TWD'?value.quote:null);setReceivedAt(Date.now());setStep(6);if(backend.capabilities.orderRead){void auth.token().then(token=>request<Order|null>('/api/orders/by-hold/'+encodeURIComponent(holdId),{token})).then(result=>{const restored=unwrap(result);if(restored){setOrder(restored);setUncertain(false);setParams(p=>{const next=new URLSearchParams(p);next.set('order',restored.orderNo);return next},{replace:true})}}).catch(e=>setMessage(e.message))}try{const checkout=JSON.parse(sessionStorage.getItem('kinu:checkout:'+auth.user!.uid+':'+holdId)??'null');if(checkout){if(typeof checkout.journeyId==='string')journeyId.current=checkout.journeyId;paymentKey.current=checkout.paymentKey;if(checkout.submitted&&!checkout.orderNo)setUncertain(true);if(checkout.orderNo)setParams(p=>{const q=new URLSearchParams(p);q.set('order',checkout.orderNo);return q})}}catch{}}}).catch(e=>{if(active)setMessage(e.message)});return()=>{active=false}
 },[params.get('hold'),auth.user?.uid,backend.capabilities.inventoryHold,draftOwner])
 useEffect(()=>{
  const orderNo=params.get('order');if(!orderNo||!auth.user||!backend.capabilities.orderRead)return
  let active=true;let timer:ReturnType<typeof setTimeout>
  const poll=async()=>{try{const next=unwrap(await request<Order>('/api/orders/'+orderNo,{token:await auth.token()}));if(!active)return;setOrder(next);setStep(6);if(isPaidBooking(next)){try{removeJourney(auth.user?.uid??'guest',journeyId.current)}catch{}navigate('/booking/complete/'+next.bookingNo,{replace:true});return}if(isPending(next.paymentStatus))timer=setTimeout(poll,3000)}catch(e){if(active)setMessage((e as Error).message)}};void poll();return()=>{active=false;clearTimeout(timer)}
 },[params.get('order'),auth.user?.uid,backend.capabilities.orderRead])
 useEffect(()=>{
  if(!uncertain||!hold||!auth.user||!backend.capabilities.orderRead)return
  let active=true;let timer:ReturnType<typeof setTimeout>
  const recover=async()=>{try{const value=unwrap(await request<Order|null>('/api/orders/by-hold/'+encodeURIComponent(hold.holdId),{token:await auth.token()}));if(!active)return;if(value){setOrder(value);setUncertain(false);setParams(p=>{const next=new URLSearchParams(p);next.set('order',value.orderNo);return next},{replace:true});return}}catch(error){if(active)setMessage((error as Error).message)}if(active)timer=setTimeout(recover,3000)}
  void recover();return()=>{active=false;clearTimeout(timer)}
 },[uncertain,hold?.holdId,auth.user?.uid,backend.capabilities.orderRead])
 // An MCP-created draft is always loaded with the website's Firebase identity.
 useEffect(()=>{const id=params.get('draftId');if(!id||!auth.user||!plan||draftOwner!==cacheKey||params.get('hold')||params.get('order')||!backend.capabilities.bookingDraft)return;let active=true;auth.token().then(token=>request<Draft>('/api/booking-drafts/'+encodeURIComponent(id),{token})).then(value=>{if(active){const restored=restoreMcpDraft(unwrap(value),id,plan.id);setDraft(restored);setStep(2);setQuote(null);setQuoteFailed(false);setMessage('正在確認草稿的當日庫存，其他資料已保留。');const revision=draftRevision.current;void readStock(restored).then(rows=>{if(!active||revision!==draftRevision.current)return;setStock({key:restored.storeId+':'+restored.date,rows,loading:false});const problem=stockMessage(restored.participants,rows,kimonos.data,belts.data,plan);setStep(problem?2:5);setMessage(problem||'已讀取本人草稿並核對當日庫存，請確認資料與取消政策，再取得正式報價。')}).catch(()=>{if(active)setMessage('當日庫存暫時無法確認，請在搭配步驟重試。')})}}).catch(e=>{if(active)setMessage(e.message)});return()=>{active=false}},[params.get('draftId'),params.get('hold'),params.get('order'),auth.user?.uid,backend.capabilities.bookingDraft,plan?.id,draftOwner,cacheKey])
 async function next(){
  if(!draft||!form.current?.reportValidity())return
  if(step===0&&!draft.storeId){setMessage('請選擇門市。');return}
  if(step===0&&(draft.participants.length<(plan?.kind==='COUPLE'?2:1)||draft.participants.length>3)){setMessage('請選擇有效的旅客人數。');return}
  if(step===1&&(!draft.date||!draft.slot)){setMessage('請選擇日期及有效時段。');return}
  if(step===2&&draft.participants.some(p=>!p.kimonoId)){setMessage('請為每位旅客選擇和服。');return}
  if(step===2||step===4){if(busy)return;setBusy(true);try{if(!await checkStock(draft))return}finally{setBusy(false)}}
  setMessage('');setStep(s=>Math.min(5,s+1))
 }
 function bookingAuthTarget(){
  const target=new URLSearchParams(params);target.set('bookingAuthReturn',authReturnId.current)
  return '/booking?'+target.toString()
 }
 function preserveForAuth(){
  if(!draft||step>5||hold)return false
  try{saveBookingAuthReturn(authReturnId.current,auth.user?.uid??'guest',{draft,step,stepVersion:2,entryKey,lookLoaded:lookReady});return true}
  catch{setMessage('無法保存目前預約，請稍後再試。');return false}
 }
 function onAuthLink(event:React.MouseEvent<HTMLAnchorElement>){if(!preserveForAuth())event.preventDefault()}
 function continueWithAuth(){if(preserveForAuth())navigate((auth.user?'/verify-email':'/login')+'?returnTo='+encodeURIComponent(bookingAuthTarget()))}
 async function fetchQuote(){
  if(!backend.capabilities.quote||quoteLock.current||busy||!draft||!draft.acceptedPolicy)return
  if(!auth.user){continueWithAuth();return}
  if(!auth.user.emailVerified){continueWithAuth();return}
  const revision=draftRevision.current
  quoteLock.current=true;setBusy(true);setMessage('');setQuote(null);setQuoteFailed(false)
  try{
   if(!await checkStock(draft))return
   validateParticipants(draft.participants);const token=await auth.token()
   const body={...draft,participants:draft.participants.map(p=>({participantId:p.id,role:p.role,kimonoId:p.kimonoId,...(p.role==='FEMALE'?{beltId:p.beltId}:{}),...(p.photoId?{photoId:p.photoId}:{}),...(p.generationId?{generationId:p.generationId}:{})}))}
   const saved=unwrap(await request<{draftId:string;version?:number}>(draft.draftId?'/api/booking-drafts/'+draft.draftId:'/api/booking-drafts',{method:draft.draftId?'PATCH':'POST',token,key:actionKey(),body}))
   const pricing=unwrap(await request<Quote>('/api/pricing/quote',{method:'POST',token,body:{draftId:saved.draftId,version:saved.version}}))
   if(revision!==draftRevision.current)return
   validateQuote(pricing)
   setNow(Date.now());setQuote(pricing);holdKey.current=actionKey()
   // Hold is only created after displaying a server-issued quote for confirmation.
   setDraft(d=>d?{...d,draftId:saved.draftId,version:saved.version}:d)
  }catch(error){if(revision===draftRevision.current){setQuoteFailed(true);setMessage((error as Error).message)}}finally{setBusy(false);quoteLock.current=false}
 }
 async function createHold(){if(!backend.capabilities.inventoryHold||quoteLock.current||busy||!quote||!draft?.draftId||!draft.acceptedPolicy)return;if(quoteExpired(quote,Date.now())){setNow(Date.now());setMessage('報價已到期，請重新取得正式報價。');return}quoteLock.current=true;setBusy(true);setMessage('');try{if(auth.user){const keyName='kinu:hold-request:'+auth.user.uid+':'+quote.quoteToken;const savedKey=sessionStorage.getItem(keyName);if(savedKey)holdKey.current=savedKey;else sessionStorage.setItem(keyName,holdKey.current)}const value=unwrap(await request<Hold>('/api/availability/holds',{method:'POST',token:await auth.token(),key:holdKey.current,body:{draftId:draft.draftId,quoteToken:quote.quoteToken}}));if(value.status!=='HELD')throw new Error('此保留已到期或已取消，請重新取得報價。');if(!value.holdId||!Number.isFinite(Date.parse(value.expiresAt))||!Number.isFinite(Date.parse(value.serverTime)))throw new Error('後端暫留資料不完整，未開放付款。');setHold(value);setQuote(value.quote?.currency==='TWD'?value.quote:quote);setReceivedAt(Date.now());setNow(Date.now());setStep(6);paymentKey.current=actionKey();if(auth.user)sessionStorage.setItem('kinu:checkout:'+auth.user.uid+':'+value.holdId,JSON.stringify({quote,journeyId:journeyId.current,paymentKey:paymentKey.current}));setParams(p=>{const next=new URLSearchParams(p);next.set('hold',value.holdId);return next})}catch(error){if(error instanceof ApiError&&error.status===409){setQuote(null);setQuoteFailed(true);slots.reload()}setMessage((error as Error).message)}finally{setBusy(false);quoteLock.current=false}}
 async function releaseHold(){
  if(!hold||busy||(order&&order.paymentStatus!=='FAILED')||uncertain)return
  setBusy(true);setMessage('')
  try{await request('/api/availability/holds/'+encodeURIComponent(hold.holdId),{method:'DELETE',token:await auth.token()});if(auth.user)sessionStorage.removeItem('kinu:checkout:'+auth.user.uid+':'+hold.holdId);setHold(null);setOrder(null);setUncertain(false);setQuote(null);setQuoteFailed(false);setStep(5);slots.reload();setParams(p=>{const next=new URLSearchParams(p);next.delete('hold');next.delete('order');return next},{replace:true})}catch(error){setMessage((error as Error).message)}finally{setBusy(false)}
 }
 async function submitPayment(prime:string){
  if(!backend.capabilities.payment||submitLock.current||!hold||!draft||!quote||remaining<=0||hold.status!=='HELD'||order||uncertain)return
  submitLock.current=true;setBusy(true);setMessage('');if(auth.user)sessionStorage.setItem('kinu:checkout:'+auth.user.uid+':'+hold.holdId,JSON.stringify({quote,journeyId:journeyId.current,paymentKey:paymentKey.current,submitted:true}))
  try{
   const value=unwrap(await request<Order>('/api/bookings',{method:'POST',token:await auth.token(),key:paymentKey.current||actionKey(),body:{...(import.meta.env.VITE_TAPPAY_SERVER_TYPE==='production'?{paymentEnvironment:'production'}:{}),holdId:hold.holdId,quoteToken:quote.quoteToken,prime,contact:{name:draft.name,email:draft.email,phone:draft.phone},cancellationPolicyVersion:'2026-10-19',acceptedCancellationPolicy:draft.acceptedPolicy}}))
   setOrder(value);if(auth.user)sessionStorage.setItem('kinu:checkout:'+auth.user.uid+':'+hold.holdId,JSON.stringify({quote,journeyId:journeyId.current,paymentKey:paymentKey.current,submitted:true,orderNo:value.orderNo}));setParams(p=>{const next=new URLSearchParams(p);next.set('order',value.orderNo);return next})
   if(isPaidBooking(value)){try{removeJourney(auth.user?.uid??'guest',journeyId.current)}catch{}navigate('/booking/complete/'+value.bookingNo)}
  }catch(error){setMessage((error as Error).message);if(!(error instanceof ApiError)||error.status===0||error.status>=500){setUncertain(true);try{const found=unwrap(await request<Order|null>('/api/orders/by-hold/'+encodeURIComponent(hold.holdId),{token:await auth.token()}));if(found){setOrder(found);setUncertain(false);setParams(p=>{const next=new URLSearchParams(p);next.set('order',found.orderNo);return next})}}catch{}}}finally{setBusy(false);submitLock.current=false}
 }
 function rememberJourney(event:React.MouseEvent<HTMLAnchorElement>){
  if(!draft||!plan||step>5||hold)return
  if(busy){event.preventDefault();return}
  try{
   const original=new URLSearchParams(params);original.delete('bookingReturn');original.delete('applyLook');original.delete('hold');original.delete('order');original.set('plan',plan.id)
   saveJourney(auth.user?.uid??'guest',{id:journeyId.current,returnTo:'/booking?'+original,draft,step,quote})
  }catch{event.preventDefault();setMessage('無法保存目前預約，請稍後再試。')}
 }
 function restartBooking(){
  if(!plan||busy||step!==5)return
  draftRevision.current++
  try{sessionStorage.removeItem(handoffStorageKey(handoff.id))}catch{}
  setHandoff({id:crypto.randomUUID()});handoffApplied.current=''
  try{sessionStorage.removeItem(cacheKey);sessionStorage.removeItem('kinu:guest-selection');if(auth.user)sessionStorage.removeItem('kinu:transfer:'+auth.user.uid);removeJourney(auth.user?.uid??'guest',journeyId.current)}catch{}
  journeyId.current=crypto.randomUUID()
  setDraft(freshBooking(plan,auth.user?.email??''));setQuote(null);setQuoteFailed(false);setHold(null);setOrder(null);setUncertain(false);setMessage('');setStep(0);setRestartNotice('已重新開始預約。')
  setParams({plan:plan.id},{replace:true})
  window.scrollTo({top:0,behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'})
 }
 if(plans.error||stores.error)return <Container><Notice tone="error">{t(plans.error||stores.error)}</Notice><Button onClick={()=>{plans.reload();stores.reload()}}>{t("重試")}</Button></Container>
 if(!plans.loading&&!plan)return <Container><Notice>{t("找不到指定方案，請重新選擇。")}</Notice><Link to="/plans">{t("探索和服方案")}</Link></Container>
 if(!draft||!plan||draftOwner!==cacheKey)return <Container><Loading/></Container>
 const planDetailsQuery=selectionQuery(plan,draft.participants)
 planDetailsQuery.set('from','catalog')
 if(draft.city)planDetailsQuery.set('city',draft.city)
 return <Container><PageHeading eyebrow="BOOK YOUR JOURNEY" title={t("預約你的和服體驗")} description={t("AI 與收藏皆可略過。每筆 1～3 人，情侶方案為兩名旅客；同門市、同時段，整筆付款。")}/>{t(!auth.user&&<Notice>{t("可先填寫預約資料；取得正式報價與完成預約，必須登入會員並完成 Email 驗證。")} <Link className="underline" onClick={onAuthLink} to={'/login?returnTo='+encodeURIComponent(bookingAuthTarget())}>{t("登入／註冊")}</Link></Notice>)}{t(!backend.capabilities.booking&&<Notice>{t("目前使用教學示範資料；登入並完成信箱驗證後，可取得後端正式報價並暫留資源 10 分鐘。付款尚未開放，保留不代表預約成立。")}</Notice>)}{t(auth.user&&!auth.user.emailVerified&&<Notice>{t("正式報價、付款及其他會員功能須先")} <Link className="underline" onClick={onAuthLink} to={'/verify-email?returnTo='+encodeURIComponent(bookingAuthTarget())}>{t("完成信箱驗證")}</Link>{t("。目前可先挑選門市、日期與搭配。")}</Notice>)}{t(restartNotice&&<Notice>{t(restartNotice)}</Notice>)}<ol aria-label={t("預約進度")} className="mb-9 grid grid-cols-3 gap-2 md:grid-cols-6">{t(steps.map((label,i)=><li key={label} className={`border-b-2 px-1 py-3 text-[11px] ${i===step?'border-vermilion text-vermilion':i<step?'border-forest text-forest':'border-line text-muted'}`}>{t(i+1)}. {t(label)}</li>))}</ol><div className="grid items-stretch gap-8 lg:grid-cols-[1.5fr_1fr]"><div className="flex min-w-0 flex-col gap-5"><Panel><form ref={form} onSubmit={e=>{e.preventDefault();void next()}} className="space-y-6"><h2 className="font-serif text-2xl">{t(step<6?`${step+1} / 6　${steps[step]}`:'信用卡付款與確認')}</h2>{step===2&&message&&<Notice tone="error">{t(message)}</Notice>}{t(step===0&&<><Field label={t("和服方案")}><Select value={plan.id} onChange={e=>setParams({plan:e.target.value})}>{t(plans.data.map(p=><option key={p.id} value={p.id}>{t(p.name)}</option>))}</Select></Field><Field label={t("城市－指定門市")}><Select required value={draft.storeId} onChange={e=>{const store=stores.data.find(s=>s.id===e.target.value);if(store)change(changeBookingStore(draft,store));else change({storeId:'',date:'',slot:'',acceptedPolicy:false})}}><option value="">{t("選擇城市與門市")}</option>{t(stores.data.filter(s=>planCities(plan).includes(s.city.toLowerCase())&&(!plan.storeIds||plan.storeIds.includes(s.id))).sort((a,b)=>Number(b.city.toLowerCase()==='tokyo')-Number(a.city.toLowerCase()==='tokyo')).map(s=><option key={s.id} value={s.id}>{t(s.name)}</option>))}</Select></Field><Field label={t("旅客人數")}><Select value={draft.participants.length} onChange={e=>change(changeBookingParty(draft,Number(e.target.value),plan))}>{t([1,2,3].filter(n=>plan.kind!=='COUPLE'||n>=2).map(n=><option value={n} key={n}>{t(n)} {t("位旅客")}</option>))}</Select></Field><Notice>{t(plan.kind==='COUPLE'?'情侶方案占兩位旅客、兩件和服。':'每位旅客各自選擇和服。')}{t("全員資源需同時可提供，不部分成立。")}</Notice></>)}{t(step===1&&<><Field label={t("日本當地體驗日期")}><InventoryCalendar required focusMonthOnChange label={t("日本當地體驗日期")} min={bookingWindow.data?.from??localDate()} max={bookingWindow.data?.through} value={draft.date} onChange={date=>change({date,slot:''})}/></Field>{bookingWindow.data&&<p className="text-xs leading-7 text-muted">{t('目前開放未來 12 個月，每日更新。可預約日期：')} {bookingWindow.data.from} ～ {bookingWindow.data.through} {t('（日本時間）')}</p>}<Field label={t("可預約時段") + " " + t("（日本時間）")}><Select required value={draft.slot} onChange={e=>change({slot:e.target.value})}><option value="">{t("選擇時段")}</option>{t(slots.data.filter(s=>s.available!==false).map(s=><option value={s.id} key={s.id}>{t(s.label??s.startTime??s.id)}</option>))}</Select></Field>{t(slots.error&&<Notice tone="error">{t(slots.error)}</Notice>)}{t(!backend.capabilities.booking&&<Notice>{t("時段已扣除有效保留名額；選擇時段不會保留資源，確認報價後仍須同時檢查全員商品與名額。")}</Notice>)}{t(!slots.loading&&!slots.error&&!slots.data.length&&<Notice>{t(!apiConfigured?'後端未連接，尚無真實可預約時段。可使用下方「檢視下一步」檢查版面，不會保留名額。':availabilityMessage(slots.status))}</Notice>)}</>)}{t(step===2&&draft.participants.map((person,i)=><div key={person.id} className="space-y-4 border-t border-line pt-5"><Field label={t(`旅客 ${i+1} · 和服角色`)}><Select value={person.role} disabled={plan.kind==='COUPLE'&&i<2} onChange={e=>change({participants:updateParticipant(draft.participants,person.id,{role:e.target.value as 'FEMALE'|'MALE',kimonoId:''})})}><option value="FEMALE">{t("女生和服")}</option><option value="MALE">{t("男生和服")}</option></Select></Field><Field label={t("和服（統一尺寸）")}><Select required value={person.kimonoId} onChange={e=>change({participants:updateParticipant(draft.participants,person.id,{kimonoId:e.target.value})})}><option value="">{t("選擇和服款式")}</option>{person.kimonoId&&!availableKimonos(person,draft.participants,kimonos.data,inventory).some(k=>k.id===person.kimonoId)&&<option value={person.kimonoId} disabled>{t(kimonos.data.find(k=>k.id===person.kimonoId)?.name??'所選和服')} · {t('待重新確認庫存')}</option>}{t(availableKimonos(person,draft.participants,kimonos.data,inventory).map(k=><option key={k.id} value={k.id}>{t(k.name)}</option>))}</Select></Field><BeltSelection participant={person} plan={plan} belts={availableBelts(person,draft.participants,belts.data,plan,kimonos.data.find(k=>k.id===person.kimonoId),inventory)} onChange={beltId=>change({participants:updateParticipant(draft.participants,person.id,{beltId})})}/>{person.role==='FEMALE'&&person.beltId&&!availableBelts(person,draft.participants,belts.data,plan,kimonos.data.find(k=>k.id===person.kimonoId),inventory).some(b=>b.id===person.beltId)&&<Notice tone="error">{t(belts.data.find(b=>b.id===person.beltId)?.name??'所選腰帶')}{t('當日數量不足或不適用，請選擇下方搭配圖片或基本腰帶。')}</Notice>}{(!inventory||!availableKimonos(person,draft.participants,kimonos.data,inventory).length)&&<Notice>{t(stock.loading?'正在查詢當日庫存…':inventory?'此角色當日暫無足量和服，請返回日期或門市選擇其他安排。':'當日庫存暫時無法確認，其他資料已保留。')}<Button type="button" disabled={busy||stock.loading} onClick={()=>void checkStock(draft)}>{t('重試查詢庫存')}</Button></Notice>}</div>))}{t(step===3&&<><Check checked={!!plan.includedPhotographyOptionIds?.includes('photo-outdoor')||draft.photography} disabled={!!plan.includedPhotographyOptionIds?.includes('photo-outdoor')||!photography.data.some(p=>p.id==='photo-outdoor')} onChange={e=>change({photography:e.target.checked})}>{t(plan.includedPhotographyOptionIds?.includes('photo-outdoor')?'方案已包含室外拍攝，不重複加價':'加購室外拍攝 · '+(photography.data.find(p=>p.id==='photo-outdoor')?.priceTwd!=null?money(photography.data.find(p=>p.id==='photo-outdoor')!.priceTwd!):'資料載入中'))}</Check><Notice>{t(photography.data.find(p=>p.id==='photo-outdoor')?.description)} {t("棚拍以實體門市現場洽詢為準，不納入網站報價與付款。")}</Notice><Link onClick={rememberJourney} to={journeyLink("/photography",journeyId.current)} className="inline-block text-sm underline">{t("查看外拍比較")}</Link></>)}{t(step===4&&<><Field label={t("聯絡人姓名")}><input required value={draft.name} onChange={e=>change({name:e.target.value})} className={inputClass} maxLength={40} autoComplete="name"/></Field><Field label={t("電子郵件")}><input required type="email" value={draft.email} onChange={e=>change({email:e.target.value})} className={inputClass} maxLength={40} autoComplete="email"/></Field><Field label={t("聯絡電話（含國碼）")}><input required type="tel" value={draft.phone} onChange={e=>change({phone:e.target.value})} className={inputClass} maxLength={16} pattern="\+?[1-9][0-9]{3,14}" autoComplete="tel"/></Field></>)}{t(step===5&&<><div className="space-y-3 text-sm leading-7"><p>{t("方案：")}{t(plan.name)}</p><p>{t("門市：")}{t(stores.data.find(s=>s.id===draft.storeId)?.name??'尚未選擇')}</p><p>{t("日期：")}{t(draft.date||'尚未選擇')} {t("· 日本時間")}</p><p>{t("旅客：")}{t(draft.participants.length)} {t("人；和服均為統一尺寸")}</p><p>{t("配件：女生僅腰帶，男生無配件")}</p>{(draft.draftId||handoff.value)&&<><p>{t("預約時段：")}{t(slots.data.find(s=>s.id===draft.slot)?.label??slots.data.find(s=>s.id===draft.slot)?.startTime??draft.slot)}</p>{draft.participants.map((person,index)=><p key={person.id}>{t("旅客：")}{index+1} · {t(person.role==='FEMALE'?'女生和服':'男生和服')} · {t(kimonos.data.find(k=>k.id===person.kimonoId)?.name??person.kimonoId)}{person.role==='FEMALE'&&<> · {t(belts.data.find(b=>b.id===person.beltId)?.name??'基本腰帶（不加購）')}</>}</p>)}<p>{t("攝影：")}{t(plan.includedPhotographyOptionIds?.includes('photo-outdoor')?'方案已包含室外拍攝，不重複加價':draft.photography?'加購室外拍攝':'不加購攝影服務。')}</p><p>{t("聯絡人：")}{draft.name}</p><p>{t("電子郵件")}: {draft.email}</p><p>{t("聯絡電話（含國碼）")}: {draft.phone}</p></>}</div><Check checked={draft.acceptedPolicy} onChange={e=>change({acceptedPolicy:e.target.checked})}>{t("我已確認搭配、聯絡資料及")} <Link to="/cancellation" className="underline">{t("取消退款政策")}</Link>{t("：距開始時間超過 7×24 小時全退，等於或少於不退。")}</Check><BookingQuote accessNotice={<MemberAccessNotice feature="取得正式報價與完成預約" returnTo={bookingAuthTarget()} onNavigate={onAuthLink}/>} authAction={!auth.user?.emailVerified?{label:auth.user?'驗證 Email 以取得正式報價':'登入會員以取得正式報價',onAction:continueWithAuth}:undefined} quote={quote} expired={expired} failed={quoteFailed} busy={busy} disabled={!auth.user?.emailVerified||!backend.capabilities.quote||!draft.acceptedPolicy} onAction={()=>void (quote&&!expired?createHold():fetchQuote())}/></>)}{t(step===6&&<>{t(hold&&<Notice><span className="inline-flex items-center gap-2"><Clock3 size={16}/>{t(remaining>0?`暫留剩餘 ${Math.floor(remaining/60)}:${String(remaining%60).padStart(2,'0')}`:'暫留期限已到，須由後端確認交易狀態')}</span><p>{t("重新整理不延長期限。倒數結束不代表待確認交易已釋放。")}</p></Notice>)}{t(order?<Notice><strong>{t("訂單")} {t(order.orderNo)}</strong><p>{t("狀態：")}{t(paymentLabel(order.paymentStatus,order))}</p><p>{t(paymentExplanation(order.paymentStatus,order))}</p>{t(order.paymentStatus==='PAYMENT_PENDING'&&tappayPaymentUrl(order.paymentUrl)&&!returnedFromPayment&&redirectPhase==='redirecting'&&<p>{t('正在前往銀行付款驗證…')}</p>)}{t(order.paymentStatus==='PAYMENT_PENDING'&&tappayPaymentUrl(order.paymentUrl)&&!returnedFromPayment&&redirectPhase==='interrupted'&&<><Button type="button" className="mt-4" onClick={()=>{retryRedirect.current=true;setRedirectRetry(n=>n+1)}}>{t('繼續付款驗證')}</Button><p>{t('接續原訂單，不會建立新的付款訂單。')}</p></>)}{t(isPending(order.paymentStatus)&&(returnedFromPayment||order.paymentStatus!=='PAYMENT_PENDING'||!tappayPaymentUrl(order.paymentUrl))&&<p>{t('正在確認付款結果…')}</p>)}<p>{t(isPending(order.paymentStatus)?'付款處理中，請查看原單，請勿再付一次。':'請依後端最終狀態處理；確認失敗及資源釋放後才可重新預約。')}</p></Notice>:uncertain?<Notice tone="error">{t("付款送出結果尚未確認，已停用再次付款。請由後端以原請求識別查核交易，不要建立第二筆付款。")}</Notice>:<>{t(!quote&&<Notice>{t("無法恢復正式報價，已停止付款；請先確認原 hold 及交易結果後再重新預約。")}</Notice>)}{t(backend.capabilities.payment?<PaymentFields disabled={busy||!hold||hold.status!=='HELD'||!Number.isFinite(remaining)||remaining<=0||!quote||quote.currency!=='TWD'} onPrime={submitPayment}/>:<Notice>{t(hold?.status==='HELD'&&remaining>0?'已保留商品與名額；付款尚未開放，不會收集卡號或扣款。保留到期會自動釋放。':'此保留已到期或已取消；請返回摘要重新取得報價。')}</Notice>)}</>)}</>)}{t(message&&step!==2&&<Notice tone="error">{t(message)}</Notice>)}<div className="flex flex-wrap justify-between gap-3 border-t border-line pt-6">{t(step>0&&step<6?<Button type="button" onClick={()=>{setRestartNotice('');draftRevision.current++;setStep(s=>s-1);setQuote(null);setQuoteFailed(false);setMessage('')}}><ArrowLeft size={14}/>{t("上一步")}</Button>:<span/>)}{t(step===6&&hold&&(!order||order.paymentStatus==='FAILED')&&!uncertain&&<Button type="button" disabled={busy} onClick={()=>void releaseHold()}>{t("取消保留並返回摘要")}</Button>)}{t(step===5&&<Button style={{borderRadius:0}} type="button" disabled={busy} onClick={restartBooking}>{t("重新開始預約")}</Button>)}{t(step<5&&<Button variant="primary" type="submit" disabled={busy}>{t("下一步")} <ArrowRight size={14}/></Button>)}{t(!backend.capabilities.bookingDraft&&step<5&&<Button type="button" onClick={()=>setStep(s=>s+1)}>{t("檢視下一步（不送出）")}</Button>)}</div></form></Panel><div className="mt-auto"><ButtonLink className="flex-row-reverse [&>svg]:rotate-180" to={'/plans/'+plan.id+'?'+planDetailsQuery.toString()}>{t("返回方案詳情")}</ButtonLink></div></div><aside className="flex min-w-0 flex-col gap-5"><Panel><h2 className="font-serif text-xl">{t("你的旅程摘要")}</h2><img src={plan.image} alt={t(plan.name)} className="mt-5 aspect-[2/1] w-full object-cover"/><p className="mt-4 font-serif">{t(plan.name)}</p><dl className="mt-4 space-y-3 text-xs leading-6"><div className="flex justify-between"><dt>{t("城市")}</dt><dd>{t(cities[draft.city])}</dd></div><div className="flex justify-between"><dt>{t("旅客")}</dt><dd>{t(draft.participants.length)} {t("位")}</dd></div><div className="flex justify-between"><dt>{t("和服")}</dt><dd>{t("統一尺寸")}</dd></div><div className="flex justify-between"><dt>{t("正式總價")}</dt><dd>{t(quote?(expired&&step<6?'報價已到期':money(quote.total)):'取得正式報價後顯示')}</dd></div></dl><p className="mt-5 border-t border-line pt-4 text-[11px] leading-7 text-muted">{t("草稿不保留庫存。女生僅腰帶、男生無配件；情侶占兩名旅客、兩件和服，套餐不重複計價。付款成功且正式保留完成後才成立預約。")}</p></Panel><div className="mt-auto"><ButtonLink onClick={rememberJourney} to={step<6?journeyLink('/try-on?plan='+encodeURIComponent(plan.id),journeyId.current):'/try-on?plan='+encodeURIComponent(plan.id)}>{t("選用 AI 造型預覽")}</ButtonLink></div></aside></div></Container>
}

export function BookingComplete(){
  const t = useTranslation()
const{bookingNo}=useParams();const auth=useAuth();const[data,setData]=useState<{bookingNo:string;status:string;paymentStatus?:string;displayStatus?:string;ticketValidUntil?:string}|null>(null);const[error,setError]=useState('');useEffect(()=>{let active=true;if(!auth.user)return;auth.token().then(token=>request<{bookingNo:string;status:string;paymentStatus?:string}>('/api/bookings/'+bookingNo,{token})).then(v=>{if(active)setData(unwrap(v))}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[bookingNo,auth.user?.uid]);return <Container className="max-w-3xl"><Panel>{data?.status==='CONFIRMED'&&['AUTHORIZED','PAID'].includes(data.paymentStatus??'')?<CheckCircle2 className="mb-6 text-forest" size={36}/>:<Clock3 className="mb-6 text-muted" size={36}/>}<PageHeading eyebrow="YOUR BOOKING" title={t(data?'預約資料':'確認預約狀態')} description={t("此頁從後端讀取正式預約，不以網址存在或前端跳轉判定付款成功。")}/>{t(!auth.user&&<ButtonLink to={'/login?returnTo='+encodeURIComponent('/booking/complete/'+bookingNo)}>{t("必須登入會員才能查看預約") }</ButtonLink>)}{t(data&&<><p>{t("預約編號：")}{t(data.bookingNo)}</p><p className="mt-3">{t("狀態：")}{t(bookingStatus(data.status,data))}</p>{t(data.paymentStatus&&<p className="mt-3">{t("付款：")}{t(paymentLabel(data.paymentStatus,data))}</p>)}<p className="mt-3 text-xs leading-7 text-muted">{t(paymentExplanation(data.paymentStatus,data))}</p><div className="mt-6"><ButtonLink primary to={'/bookings/'+bookingNo}>{t("查看預約與票券")}</ButtonLink></div></>)}{t(error&&<Notice tone="error">{t(error)}</Notice>)}</Panel></Container>}
