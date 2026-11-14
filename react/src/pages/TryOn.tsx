import { MemberAccessNotice } from '../components/MemberAccessNotice'
import { useLanguage, useTranslation } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Camera, CheckCircle2, ImagePlus, LoaderCircle, Sparkles, Trash2 } from 'lucide-react'
import { Button, ButtonLink, Check, Container, Empty, Field, Modal, Notice, PageHeading, Panel, Select, Loading } from '../components/ui'
import { useAuth } from '../lib/auth'
import { TryOnPhotoGuidance,tryOnLimitNotice,aiImageNotice } from '../components/TryOnPhotoGuidance'
import { diagnosePhoto, diagnosisLines, unavailableDiagnosis, type PhotoDiagnosis } from '../lib/photoDiagnosis'
import { photoFileError } from '../lib/tryOnPhoto'
import { readTryOnView, saveTryOnView } from '../lib/tryOnView'
import { tryOnGallery } from '../lib/tryOnGallery'
import { tryOnReturnLink, tryOnReturnSession } from '../lib/tryOnReturn'
import { neutralModels, outfitImage } from '../lib/outfitPreviews'
import { savedGenerationId } from '../lib/savedLooks'
import { actionKey, apiConfigured, request, unwrap } from '../lib/api'
import { useBackend, usePrivateResource, useResource } from '../lib/hooks'
import { reconcileSelection, selectedPlan, selectionFromQuery, selectionQuery, useBelts, useKimonos, usePlans } from '../lib/catalogApi'
import { isJobDone, isJobFailed, planCities, updateParticipant, type Belt, type Job, type Participant, type Plan } from '../lib/domain'
import { BookingReturn } from '../components/BookingReturn'
import { useBookingJourney } from '../lib/useBookingJourney'
import { sameSelection, saveJourney } from '../lib/bookingJourney'
import { BeltSelection, GarmentSelection } from './Plans'

type PhotoState = { diagnosis?: PhotoDiagnosis; diagnosing?: boolean; file?: File; preview?: string; showMemberPreview?: boolean; consent: boolean; sessionId?: string; photoId?: string; uploading:boolean; error:string; job?: Job }
const initialPhoto = ():PhotoState => ({consent:false,showMemberPreview:false,uploading:false,error:''})
type Usage = { website?:{remaining:number;used:number;reserved:number;limit:number}; websiteRemaining?:number }

export function TryOn() {
  const t = useTranslation()
  const language = useLanguage()

  const auth=useAuth();const[params,setParams]=useSearchParams();const plans=usePlans();const belts=useBelts();const kimonos=useKimonos();const backend=useBackend();const aiEnabled=backend.capabilities.aiGeneration
  const navigate=useNavigate();const {journey,owner,returnTo,onward}=useBookingJourney()
  const plan=selectedPlan(plans.data,params.get('plan'))
  const tryOnGarments=useResource<import('../lib/domain').Kimono[]>('/api/try-on/garments',[],undefined,aiEnabled)
  const garmentOptions=aiEnabled?tryOnGarments.data:kimonos.data
  const [people,setPeople]=useState<Participant[]>(plan?selectionFromQuery(plan,params):[])
  const [photos,setPhotos]=useState<Record<string,PhotoState>>({})
  const [viewOwner,setViewOwner]=useState('')
  const photoRef=useRef(photos);photoRef.current=photos
  const diagnosisRuns=useRef(new Map<string,AbortController>())
  useEffect(()=>()=>{diagnosisRuns.current.forEach(run=>run.abort());diagnosisRuns.current.clear()},[])
  function cancelDiagnosis(id:string) { diagnosisRuns.current.get(id)?.abort();diagnosisRuns.current.delete(id) }
  async function runDiagnosis(id:string,photoUrl:string,refresh=false) {
    cancelDiagnosis(id)
    const controller=new AbortController();diagnosisRuns.current.set(id,controller)
    setPhoto(id,{diagnosing:true,diagnosis:undefined})
    const timer=setTimeout(()=>{if(diagnosisRuns.current.get(id)===controller){controller.abort('timeout');diagnosisRuns.current.delete(id);setPhoto(id,{diagnosing:false,diagnosis:unavailableDiagnosis})}},60000)
    try {
      if(refresh){
        const current=photoRef.current[id]
        const sessions=unwrap(await request<{sessionId:string;photoId?:string;photoUrl?:string}[]>('/api/try-on/sessions?planId='+encodeURIComponent(plan!.id),{token:await auth.token(),signal:controller.signal}))
        const latest=sessions.find(session=>session.sessionId===current?.sessionId&&session.photoId===current?.photoId)
        if(!latest?.photoUrl)throw new Error('Photo unavailable')
        photoUrl=latest.photoUrl
        if(diagnosisRuns.current.get(id)===controller&&!controller.signal.aborted)setPhoto(id,{preview:photoUrl})
      }
      const diagnosis=await diagnosePhoto(photoUrl,controller.signal)
      if(diagnosisRuns.current.get(id)===controller&&!controller.signal.aborted)setPhoto(id,{diagnosis})
    } catch {
      if(diagnosisRuns.current.get(id)===controller)setPhoto(id,{diagnosis:unavailableDiagnosis})
    } finally {
      clearTimeout(timer)
      if(diagnosisRuns.current.get(id)===controller){diagnosisRuns.current.delete(id);setPhoto(id,{diagnosing:false})}
    }
  }
  const [message,setMessage]=useState('');const [confirm,setConfirm]=useState<{personId:string;kind:'TRY_ON'|'SCENE'|'BELT';sourceJobId?:string;sceneId?:string}|null>(null)
  const generationKeys=useRef(new Map<string,{body:string;key:string}>())
  const [sceneChoices,setSceneChoices]=useState<Record<string,string>>({});const [busy,setBusy]=useState(false)
  const usage=usePrivateResource<Usage>('/api/account/generation-usage',{})
  const edits=useResource<{enabled:boolean;assets:{id:string;kind:string;name:string;imageUrl:string}[]}>('/api/try-on/edit-options',{enabled:false,assets:[]},undefined,aiEnabled)
  const scenes={data:edits.data.assets.filter(a=>a.kind==='SCENE')}
  const history=usePrivateResource<Job[]>('/api/try-on/generations',[])
  const urls=useRef(new Set<string>())
  useEffect(()=>()=>{urls.current.forEach(url=>URL.revokeObjectURL(url))},[])
  useEffect(()=>{
    if(!plan)return
    diagnosisRuns.current.forEach(run=>run.abort());diagnosisRuns.current.clear()
    const next=selectionFromQuery(plan,params)
    const returned=params.get('memberReturn')==='1'?(journey?.selection?.planId===plan.id?journey.selection.participants:next):journey?.draft.planId===plan.id?journey.draft.participants:next
    setViewOwner(JSON.stringify([auth.user?.uid,plan.id]))
    setPeople(returned)
    urls.current.forEach(url=>URL.revokeObjectURL(url));urls.current.clear();setPhotos({});setSceneChoices(Object.fromEntries(returned.filter(person=>params.has('viewScene.'+person.id)).map(person=>[sceneChoiceKey(person),params.get('viewScene.'+person.id)!])));setMessage('')
  },[plan?.id,auth.user?.uid])
  useEffect(()=>{if(plan&&!kimonos.loading&&!tryOnGarments.loading&&!belts.loading&&!kimonos.error&&!belts.error)setPeople(p=>{const next=reconcileSelection(p,plan,garmentOptions,belts.data);return next})},[plan,kimonos.data,tryOnGarments.data,aiEnabled,belts.data,kimonos.loading,tryOnGarments.loading,belts.loading,people])
  useEffect(()=>{if(!aiEnabled||!auth.user?.emailVerified)return;const refresh=()=>{history.reload();usage.reload()};const timer=setInterval(refresh,240000);window.addEventListener('focus',refresh);return()=>{clearInterval(timer);window.removeEventListener('focus',refresh)}},[aiEnabled,auth.user?.uid])
  function sceneChoiceKey(person:Participant) {
    return JSON.stringify([auth.user?.uid,plan?.id,person.id,person.role,person.kimonoId,person.beltId??null])
  }
  function rememberedView(person:Participant) {
    try { return readTryOnView(window.sessionStorage,auth.user?.uid??'',plan?.id??'',person) } catch { return undefined }
  }
  function viewSession(person:Participant) {
    const remembered=rememberedView(person)
    const query=new URLSearchParams(params)
    if(!query.has('viewSession.'+person.id)&&remembered)query.set('viewSession.'+person.id,remembered.sessionId)
    return photos[person.id]?.sessionId??tryOnReturnSession(query,history.data,plan?.id??'',person)
  }
  function viewScene(person:Participant) {
    return sceneChoices[sceneChoiceKey(person)]??rememberedView(person)?.sceneId??''
  }
  useEffect(()=>{
    if(!plan||!auth.user?.uid||history.loading||viewOwner!==JSON.stringify([auth.user.uid,plan.id]))return
    for(const person of people){
      const gallery=tryOnGallery(history.data,photos[person.id]?.job,plan.id,person,viewSession(person))
      if(gallery.sessionId)try { saveTryOnView(window.sessionStorage,auth.user.uid,plan.id,person,{sessionId:gallery.sessionId,sceneId:viewScene(person)}) } catch { /* Disabled browser storage. */ }
    }
  },[people,photos,sceneChoices,history.data,history.loading,plan?.id,auth.user?.uid,viewOwner])
  function setPhoto(id:string,patch:Partial<PhotoState>) {setPhotos(all=>({...all,[id]:{...(all[id]??initialPhoto()),...patch}}))}
  function chooseFile(id:string,file?:File) {
    if(!file)return
    cancelDiagnosis(id);setPhoto(id,{diagnosis:undefined,diagnosing:false})
    const error=photoFileError(file);if(error){setPhoto(id,{file:undefined,preview:undefined,showMemberPreview:false,photoId:undefined,sessionId:undefined,job:undefined,error});return}
    const old=photos[id]?.preview;if(old){URL.revokeObjectURL(old);urls.current.delete(old)}
    const preview=/\.hei[cf]$/i.test(file.name)?undefined:URL.createObjectURL(file);if(preview)urls.current.add(preview)
    setPhoto(id,{file,preview,showMemberPreview:true,sessionId:undefined,photoId:undefined,job:undefined,error:''})
  }
  async function upload(person:Participant) {
    const photo=photos[person.id];if(!plan||!aiEnabled||!photo?.file||!photo.consent)return
    cancelDiagnosis(person.id);setPhoto(person.id,{diagnosis:undefined,diagnosing:false})
    setPhoto(person.id,{uploading:true,error:''})
    try {
      const token=await auth.token()
      const session=unwrap(await request<{sessionId:string}>('/api/try-on/sessions',{method:'POST',token,key:actionKey(),body:{planId:plan.id,participantId:person.id,consent:{accepted:true,version:'2026-10-22',role:person.role}}}))
      setPhoto(person.id,{sessionId:session.sessionId})
      const url=unwrap(await request<{uploadUrl:string;photoId:string;method?:string;headers?:Record<string,string>}>(`/api/try-on/sessions/${session.sessionId}/upload-url`,{method:'POST',token,body:{fileName:photo.file.name,contentType:photo.file.type,size:photo.file.size}}))
      const response=await fetch(url.uploadUrl,{method:url.method??'PUT',headers:url.headers??{'Content-Type':photo.file.type},body:photo.file})
      if(!response.ok){const value=await response.json().catch(()=>null);throw new Error(value?.error?.message??'照片上傳失敗，請重新嘗試。')}
      const validation=unwrap(await request<{status:string;photoId:string;photoUrl?:string;issues?:string[]}>(`/api/try-on/sessions/${session.sessionId}/validate`,{method:'POST',token,body:{photoId:url.photoId}}))
      if(!['VALID','VALIDATED','READY','valid'].includes(validation.status))throw new Error(validation.issues?.join('；')??'照片格式檢查未通過。')
      if(photoRef.current[person.id]?.file!==photo.file)return
      setPhoto(person.id,{sessionId:session.sessionId,photoId:validation.photoId,preview:validation.photoUrl??photo.preview,showMemberPreview:true,file:undefined,uploading:false});history.reload()
      void runDiagnosis(person.id,validation.photoUrl??photo.preview??'')
    }catch(error){setPhoto(person.id,{uploading:false,error:(error as Error).message})}
  }
  async function deletePhoto(personId:string) {
    cancelDiagnosis(personId);setPhoto(personId,{diagnosing:false})
    const p=photos[personId]
    try{if(p?.sessionId)await request(`/api/try-on/sessions/${p.sessionId}/photo`,{method:'DELETE',token:await auth.token()});if(p?.preview){URL.revokeObjectURL(p.preview);urls.current.delete(p.preview)};setPhotos(all=>({...all,[personId]:initialPhoto()}));history.reload()}catch(error){setMessage((error as Error).message)}
  }
  function selectedReference(person:Participant) {
    const garment=garmentOptions.find(k=>k.id===person.kimonoId)
    const path=person.role==='FEMALE'?outfitImage(person.role,person.kimonoId,person.beltId??null,garment):garment?.imageUrl
    return path?new URL(path,new URL(import.meta.env.VITE_API_BASE_URL||location.origin,location.origin)).href:null
  }
  function editReference(personId:string,kind:'SCENE'|'BELT',sceneId?:string) {
    const person=people.find(p=>p.id===personId)
    const id=kind==='SCENE'?sceneId:person?.beltId??'basic-'+person?.kimonoId
    const path=edits.data.assets.find(a=>a.id===id)?.imageUrl
    return path?new URL(path,new URL(import.meta.env.VITE_API_BASE_URL||location.origin,location.origin)).href:undefined
  }
  async function generate() {
    if(!aiEnabled||!confirm||!plan)return
    const person=people.find(p=>p.id===confirm.personId)!;const photo=photos[person.id]??initialPhoto()
    setBusy(true);setMessage('')
    try {
      if(!person.kimonoId)throw new Error('請先選擇這位旅客的和服。')
      if(person.role==='FEMALE'&&!garmentOptions.find(k=>k.id===person.kimonoId)?.outfitPreviews?.length)throw new Error('搭配素材服務尚未更新，暫時無法送出生成。')
      if(!selectedReference(person))throw new Error('所選商品圖片尚未補齊，暫時無法生成試穿圖。')
      if(!photo.consent||!photo.photoId)throw new Error('請先同意、上傳並通過這位旅客的照片格式檢查。')
      const token=await auth.token();const sessionId=photo.sessionId
      if(confirm.kind!=='TRY_ON'&&!confirm.sourceJobId)throw new Error('請先完成這次上傳照片的和服試穿圖。')
      const path=confirm.kind!=='TRY_ON'?`/api/try-on/jobs/${confirm.sourceJobId}/${confirm.kind==='SCENE'?'scene':'belt'}-generations`:`/api/try-on/sessions/${sessionId}/generations`
      const body=confirm.kind==='SCENE'?{sceneId:confirm.sceneId,confirmed:true}:confirm.kind==='BELT'?{beltId:person.beltId??null,confirmed:true}:{planId:plan.id,kimonoId:person.kimonoId,participantId:person.id,beltId:person.role==='FEMALE'?person.beltId??null:null,photoId:photo.photoId,confirmed:true}
      const operationId=person.id+':'+confirm.kind;const signature=JSON.stringify({path,body});const previous=generationKeys.current.get(operationId);const key=previous?.body===signature?previous.key:actionKey();generationKeys.current.set(operationId,{body:signature,key})
      const job=unwrap(await request<Job>(path,{method:'POST',token,key,body}));generationKeys.current.delete(operationId)
      setPhoto(person.id,{job});setConfirm(null);usage.reload();history.reload()
    }catch(error){setMessage((error as Error).message)}finally{setBusy(false)}
  }
  const awaitingReview=Object.values(photos).some(p=>p.job?.status==='UNKNOWN')
  const activeJobs=Object.entries(photos).filter(([,p])=>p.job&&!isJobDone(p.job.status)&&!isJobFailed(p.job.status)).map(([id,p])=>id+':'+p.job!.jobId).join(',')
  useEffect(()=>{
    if(!activeJobs)return
    let stopped=false;let timer:ReturnType<typeof setTimeout>
    const poll=async()=>{
      try{const token=await auth.token();for(const item of activeJobs.split(',')){if(stopped)return;const[id,jobId]=item.split(':');const job=unwrap(await request<Job>('/api/try-on/jobs/'+jobId,{token}));if(!stopped){setPhoto(id,{job});if(isJobDone(job.status)||isJobFailed(job.status)){usage.reload();history.reload()}}}}catch(error){if(!stopped)setMessage((error as Error).message)}
      if(!stopped)timer=setTimeout(poll,3000)
    };timer=setTimeout(poll,1500);return()=>{stopped=true;clearTimeout(timer)}
  },[activeJobs,auth.user?.uid])
  function selectedResult(person:Participant){const photo=photos[person.id];const gallery=tryOnGallery(history.data,photo?.job,plan?.id??'',person,viewSession(person));return gallery.scenes.get(viewScene(person))??gallery.base??photo?.job}
  const confirmSource=confirm?.sourceJobId?history.data.find(job=>job.jobId===confirm.sourceJobId)??Object.values(photos).map(photo=>photo.job).find(job=>job?.jobId===confirm.sourceJobId):undefined
  function carrySelection(){if(!plan||!auth.user?.emailVerified)return;try{sessionStorage.setItem('kinu:transfer:'+auth.user.uid,JSON.stringify({planId:plan.id,participants:people.map(person=>({...person,kimonoId:kimonos.data.some(k=>k.id===person.kimonoId)?person.kimonoId:'',photoId:photos[person.id]?.photoId,generationId:savedGenerationId(selectedResult(person),person.kimonoId,Date.now(),person.role==='FEMALE'?person.beltId??null:undefined)}))}))}catch{}}
  async function saveLook(){if(!plan||!backend.capabilities.looks)return;try{await request('/api/looks',{method:'POST',token:await auth.token(),key:actionKey(),body:{planId:plan.id,participants:people.map(person=>({...person,generationId:savedGenerationId(selectedResult(person),person.kimonoId,Date.now(),person.role==='FEMALE'?person.beltId??null:undefined)}))}});setMessage('造型已保存。');navigate(onward(tryOnReturnLink('/looks',tryOnReturnQuery)))}catch(error){setMessage((error as Error).message)}}
  const selectionChanged=!!journey&&!sameSelection(journey.draft,{planId:plan?.id??'',participants:people})
  function rememberMemberSelection(event:React.MouseEvent<HTMLAnchorElement>){
    if(!journey||!plan)return
    try{saveJourney(owner,{...journey,selection:{planId:plan.id,participants:people}})}
    catch{event.preventDefault();setMessage('無法保存搭配，請稍後再試。')}
  }
  function applyAndReturn(){
    if(!journey||!plan||!returnTo)return
    try{
      saveJourney(owner,{...journey,selection:{planId:plan.id,participants:people.map(person=>({...person,kimonoId:kimonos.data.some(k=>k.id===person.kimonoId)?person.kimonoId:'',photoId:photos[person.id]?.photoId??person.photoId,generationId:savedGenerationId(selectedResult(person),person.kimonoId,Date.now(),person.role==='FEMALE'?person.beltId??null:undefined)??person.generationId}))}})
      const target=new URL(returnTo,window.location.origin);target.searchParams.set('plan',plan.id);target.searchParams.set('applyLook','1');navigate(target.pathname+target.search)
    }catch{setMessage('無法保存搭配，請稍後再試。')}
  }
  if(plans.loading)return <Container><Loading/></Container>
  if(plans.error)return <Container><Notice tone="error">{t(plans.error)}</Notice><Button onClick={plans.reload}>{t("重試")}</Button></Container>
  if(!plan)return <Container><Empty>{t("沒有可供試穿的方案，請先完成商品建檔。")}</Empty></Container>
  const bookingPeople=people.map(p=>({...p,kimonoId:kimonos.data.some(k=>k.id===p.kimonoId)?p.kimonoId:'',beltId:p.role==='FEMALE'?p.beltId:null}))
  const previewReturnQuery=selectionQuery(plan,bookingPeople)
  if(params.get('from')==='plan-detail')previewReturnQuery.set('from','plan-detail')
  const city=params.get('city');if(city&&planCities(plan).includes(city))previewReturnQuery.set('city',city)
  const bookingQuery=new URLSearchParams(previewReturnQuery);bookingQuery.set('from','tryon')
  const tryOnReturnQuery=selectionQuery(plan,people)
  for(const key of ['from','city']){const value=previewReturnQuery.get(key);if(value)tryOnReturnQuery.set(key,value)}
  for(const person of people){
    const photo=photos[person.id]
    const gallery=tryOnGallery(history.data,photo?.job,plan.id,person,viewSession(person))
    if(gallery.sessionId)tryOnReturnQuery.set('viewSession.'+person.id,gallery.sessionId)
    const sceneId=viewScene(person);if(sceneId)tryOnReturnQuery.set('viewScene.'+person.id,sceneId)
  }
  const generationsPath=onward(tryOnReturnLink('/account/generations',tryOnReturnQuery))
  const memberReturnQuery=new URLSearchParams(tryOnReturnQuery);memberReturnQuery.set('memberReturn','1')
  const memberReturnTo=onward('/try-on?'+memberReturnQuery.toString())
  return <Container><PageHeading eyebrow="AI STYLING · OPTIONAL" title={t("預覽，屬於你的造型")} description={t("選擇和服並上傳照片，預覽自己的穿搭。情侶的兩張照片獨立管理；每次生成須另外確認。")}/>{t(!auth.user&&<Notice>{t("上傳或生成前請先")} <Link className="underline" onClick={rememberMemberSelection} to={'/login?returnTo='+encodeURIComponent(memberReturnTo)}>{t("登入會員")}</Link>{t("。可先檢視表單，或略過 AI 直接預約。")}</Notice>)}{t(auth.user&&!auth.user.emailVerified&&<Notice>{t("請先")} <Link className="underline" onClick={rememberMemberSelection} to={'/verify-email?returnTo='+encodeURIComponent(memberReturnTo)}>{t("完成信箱驗證")}</Link>{t("，再上傳照片、生成圖片或使用收藏。")}</Notice>)}{t(!aiEnabled&&<Notice>{t("方案、和服與腰帶已使用後端示範資料；AI 生成及照片上傳服務尚未啟用。可先挑選搭配。")}</Notice>)}{t(aiEnabled&&<Notice>{t("選擇六款和服素材並上傳本人照片；Google 可能調整姿勢或鞋子。女生可選和服與腰帶，試穿使用對應的預製搭配圖。預約仍會依門市、日期與實際庫存查核。")}</Notice>)}{t((kimonos.error||tryOnGarments.error||belts.error)&&<Notice tone="error">{t(kimonos.error||tryOnGarments.error||belts.error)}</Notice>)}<div className={people.length>1?'min-w-0':'mx-auto w-full min-w-0 max-w-[720px]'}><div className="mb-8 w-full max-w-[360px]"><Field label={t("試穿方案")}><Select value={plan.id} onChange={e=>setParams(p=>{const next=new URLSearchParams(p);next.set('plan',e.target.value);return next})}>{t(plans.data.map(p=><option key={p.id} value={p.id}>{t(p.name)}{t(p.kind==='COUPLE'?'（雙人）':'')}</option>))}</Select></Field></div><div className={`grid min-w-0 gap-6 ${people.length>1?'lg:grid-cols-2':''}`}>{t(people.map(person=>{const photo=photos[person.id]??initialPhoto();const label=person.role==='FEMALE'?'女生':'男生';const preset=person.kimonoId?outfitImage(person.role,person.kimonoId,person.beltId??null,person.role==='FEMALE'?garmentOptions.find(k=>k.id===person.kimonoId):undefined):null;const preview=photo.file||photo.showMemberPreview?photo.preview:preset??neutralModels[person.role];const gallery=tryOnGallery(history.data,photo.job,plan.id,person,viewSession(person));const sceneId=viewScene(person);const sceneReference=scenes.data.find(scene=>scene.id===sceneId);const sceneJob=gallery.scenes.get(sceneId);const baseJob=gallery.base;const pendingJob=photo.job&&!isJobDone(photo.job.status)&&!isJobFailed(photo.job.status)?photo.job:undefined;const displayJob=pendingJob??sceneJob??baseJob??photo.job??gallery.latest;const image=displayJob?.imageUrl??displayJob?.resultUrl;const matchesSelection=displayJob?.kimonoId===person.kimonoId&&(person.role==='MALE'||['PRESET_OUTFIT','EDITED_OUTFIT'].includes(displayJob?.referenceKind??'')&&(displayJob?.beltId??null)===(person.beltId??null));return <Panel key={person.id} className="min-w-0"><div className="mb-6 flex items-center justify-between"><h2 className="font-serif text-2xl">{t(label)}{t("造型")}</h2><span className="text-[10px] tracking-wider text-muted">UNIFORM SIZE</span></div><div className={`tryon-photo-preview relative flex min-w-0 w-full items-center justify-center border border-dashed border-line bg-wash/40 ${preview?'':'h-40 md:h-[200px]'}`}>{t(preview?<img src={preview} alt={photo.showMemberPreview?t(label+'照片本機預覽'):language==='en'?(person.role==='FEMALE'?'Female model outfit preview':'Male model outfit preview'):label+'模特兒穿搭示意圖'} className="block h-auto max-h-[280px] w-auto max-w-full object-contain md:max-h-[360px]"/>:<div className="min-w-0 max-w-full px-5 text-center text-muted [overflow-wrap:anywhere]"><Camera size={24} strokeWidth={1} className="mx-auto"/><p className="mt-3 font-serif">{t(photo.file?'HEIC 照片待後端轉換預覽':'上傳'+label+'照片')}</p></div>)}</div><TryOnPhotoGuidance/><div className="mt-5 min-w-0 max-w-full [overflow-wrap:anywhere]"><Check checked={photo.consent} onChange={e=>setPhoto(person.id,{consent:e.target.checked})}>{t("我已取得這位照片當事人同意，並同意將")}{t(label)}{t("照片傳至 Google Cloud 進行 AI 試穿。原圖保存至我刪除或替換，生成圖完成起保存 7 天。")}</Check><label className="mt-3 block text-sm">{t("上傳")}{t(label)}{t("照片")}<input aria-label={t('上傳'+label+'照片')} type="file" accept="image/jpeg,image/png,image/heic,image/heif,.heic" disabled={photo.uploading||photo.diagnosing||!photo.consent||!auth.user?.emailVerified||['PROCESSING','UNKNOWN'].includes(photo.job?.status??'')} className="mt-2 block min-w-0 w-full max-w-full text-xs file:mr-3 file:border file:border-line file:bg-paper file:px-4 file:py-3 file:text-ink disabled:opacity-40" onChange={e=>chooseFile(person.id,e.target.files?.[0])}/></label><MemberAccessNotice feature="上傳照片與生成 AI 試穿圖" returnTo={memberReturnTo} onNavigate={rememberMemberSelection}/><div className="mt-4 flex flex-wrap gap-3"><Button disabled={(!photo.file&&!photo.photoId)||!photo.consent||!auth.user?.emailVerified||!aiEnabled||photo.uploading||photo.diagnosing} onClick={()=>photo.photoId&&photo.preview?void runDiagnosis(person.id,photo.preview,true):void upload(person)}>{t(photo.uploading?'格式檢查中…':photo.diagnosing?(language==='en'?'Diagnosing photo…':'人物與姿態診斷中…'):photo.photoId?(language==='en'?'Diagnose photo again':'重新診斷照片'):'上傳並檢查格式')}</Button><Button disabled={(!photo.file&&!photo.photoId)||['PROCESSING','UNKNOWN'].includes(photo.job?.status??'')} onClick={()=>void deletePhoto(person.id)}><Trash2 size={14}/>{t("刪除此人原圖")}</Button></div>{(photo.diagnosing||photo.diagnosis)&&<div className="mt-3 text-xs leading-6 text-muted" role="status" aria-label={language==='en'?label+' photo diagnosis':label+'照片診斷結果'} aria-live="polite">{photo.diagnosing?<p>{language==='en'?'Format passed; checking person, pose and framing…':'照片格式已通過，正在檢查人物與構圖…'}</p>:photo.diagnosis&&diagnosisLines(photo.diagnosis,language==='en').map((line,index)=><p key={index}>{line}</p>)}<p>{language==='en'?'No generation or quota charge. Advice only; Vertex AI acceptance and results are not guaranteed.':'診斷不生成圖片、不扣次數；結果僅供建議，不保證 Vertex AI 受理或生成效果。'}</p></div>}{t(photo.file&&<p className="mt-2 break-all text-[10px] text-muted">{t(photo.file.name)} {t("· 替換或刪除只影響這位旅客；選取檔案不會自動生成。")}</p>)}</div><div className="mt-6 w-full max-w-[400px] space-y-5"><GarmentSelection participant={person} kimonos={garmentOptions} roleLocked={plan.kind==='COUPLE'&&['female_1','male_1'].includes(person.id)} onChange={patch=>{if(patch.role&&patch.role!==person.role)setPhoto(person.id,{...initialPhoto(),file:undefined,preview:undefined,sessionId:undefined,photoId:undefined,job:undefined});const next=updateParticipant(people,person.id,patch);setPeople(next);const query=new URLSearchParams(params);for(const [key,value] of selectionQuery(plan,next))query.set(key,value);setParams(query,{replace:true})}}/>{person.role==='MALE'?<div className={people.length>1?"lg:grid lg:h-[74px] lg:items-end":undefined}><BeltSelection participant={person} plan={plan} belts={belts.data} onChange={()=>{}}/></div>:<BeltSelection participant={person} plan={plan} belts={belts.data} onChange={beltId=>{const next=updateParticipant(people,person.id,{beltId});setPeople(next);const query=new URLSearchParams(params);for(const [key,value] of selectionQuery(plan,next))query.set(key,value);setParams(query,{replace:true})}}/>}{t(aiEnabled&&<div className="flex items-start gap-4">{t(person.kimonoId&&<img src={(person.role==='MALE'?outfitImage(person.role,person.kimonoId,null):selectedReference(person))??undefined} alt={t(person.role==='MALE'?(language==='en'?"Men's preset outfit preview":'男生預製穿搭示意'):"本次試穿使用的和服參考素材")} className="h-32 w-24 object-contain"/>)}<p className="text-xs leading-6 text-muted">{t(person.role==='MALE'?(language==='en'?'Preset male model outfit matching the selected kimono.':'依所選和服顯示對應的男模預製穿搭圖。'):"依所選和服與腰帶，使用對應的預製搭配圖進行試穿。")}</p></div>)}</div><Button variant="primary" className="mt-6 max-w-full" disabled={photo.diagnosing||!aiEnabled||!auth.user?.emailVerified||!!activeJobs||awaitingReview||!selectedReference(person)||person.role==='FEMALE'&&!garmentOptions.find(k=>k.id===person.kimonoId)?.outfitPreviews?.length||!photo.photoId||!photo.consent} onClick={()=>setConfirm({personId:person.id,kind:'TRY_ON'})}><Sparkles size={16}/>{t("確認生成")}{t(label)}{t("試穿圖")}</Button>{t(<div className="mt-5 w-full max-w-[400px] space-y-4"><Field label={t("選用外拍場景")}><Select disabled={!edits.data.enabled||!scenes.data.length} value={sceneId} onChange={e=>setSceneChoices(current=>({...current,[sceneChoiceKey(person)]:e.target.value}))}><option value="">{t("原始和服試穿圖")}</option>{t(scenes.data.map(scene=><option key={scene.id} value={scene.id}>{t(scene.name)}{gallery.scenes.has(scene.id)?t('（已生成）'):''}</option>))}</Select></Field>{sceneReference&&<figure className="space-y-2"><img key={sceneReference.id} src={sceneReference.imageUrl} alt={language==='en'?t(sceneReference.name)+' scene reference':t(sceneReference.name)+'場景參考圖'} className="max-h-64 w-full border border-line object-contain"/><figcaption className="text-xs leading-6 text-muted">{language==='en'?'Scene reference · '+t(sceneReference.name)+' · Preview only; no generation used.':'場景參考圖 · '+t(sceneReference.name)+' · 僅預覽背景，不扣生成次數。'}</figcaption></figure>}<MemberAccessNotice feature="合成外拍場景" returnTo={memberReturnTo} onNavigate={rememberMemberSelection}/>{!baseJob&&!sceneJob&&<p className="text-xs text-muted">{language==='en'?'Generate a kimono try-on image first, then compose an outdoor scene.':'請先完成和服試穿圖，再合成外拍場景。'}</p>}{sceneId&&sceneJob?<p className="text-xs text-forest">{t('已切換至完成的場景圖；查看不扣生成次數。')}</p>:sceneId&&baseJob&&<><Button disabled={!photo.photoId||!photo.sessionId||baseJob?.sessionId!==photo.sessionId||!!activeJobs||awaitingReview} onClick={()=>setConfirm({personId:person.id,kind:'SCENE',sourceJobId:baseJob?.jobId,sceneId})}>{sceneId==='scene-sakura'?(language==='en'?'Generate cherry blossom scene (1 generation)':'生成櫻花場景照（另計 1 次）'):sceneId==='scene-shrine'?(language==='en'?'Generate temple garden scene (1 generation)':'生成寺院場景照（另計 1 次）'):t('確認場景生成（另計 1 次）')}</Button>{!photo.photoId&&<p className="text-xs text-muted">{t('要新增場景，請先為本次試穿上傳本人照片並生成和服試穿圖。')}</p>}</>}</div>)}{t(photo.error&&<Notice tone="error">{t(photo.error)}</Notice>)}{t(displayJob&&<div className="mt-6 border-t border-line pt-6" role="status">
  {t(isJobDone(displayJob.status)&&image&&!matchesSelection?<p className="text-sm leading-7">{language==='en'?'No AI try-on result is available for the current outfit. See the model outfit preview above.':'目前搭配尚無 AI 試穿結果，請先查看上方模特兒穿搭示意圖。'}</p>:isJobDone(displayJob.status)&&image?<><img src={image} alt={t(label+' AI 試穿參考圖')} className="max-h-96 w-full object-contain"/><p className="mt-2 text-xs leading-6 text-muted">{t(aiImageNotice(displayJob.kind))}</p><p className="mt-3 flex items-center gap-2 text-xs text-forest"><CheckCircle2 size={14}/>{t(displayJob.sessionId===photo.sessionId&&photo.photoId?'生成完成 · 圖片保存期限以後端為準':'既有生成結果；切換顯示不會重新生成或扣次。')}</p></>:isJobFailed(displayJob.status)?<Notice tone="error">{t(displayJob.message??'生成未成功，請先查看原因。')}</Notice>:<p className="flex items-center gap-3 text-sm"><LoaderCircle className="animate-spin" size={16}/>{t(displayJob.status==='QUEUED'?'任務已排入佇列，等待生成。':'生成處理中，請勿重複提交。')}</p>)}
  {t(displayJob.quotaState==='RELEASED'&&<p className="mt-2 text-xs text-muted">{t("本次未扣生成次數，暫占額度已釋放。")}</p>)}
  {t(displayJob.quotaState==='RESERVED'&&<p className="mt-2 text-xs text-muted">{t("暫占 1 次額度，結果確認後才結算；請勿重複提交。")}</p>)}
  {isJobDone(photo.job?.status??'')&&edits.data.enabled&&person.role==='FEMALE'&&photo.photoId&&photo.job?.sessionId===photo.sessionId&&photo.job?.kimonoId===person.kimonoId&&(photo.job?.beltId??null)!==(person.beltId??null)&&<Button className="mt-5" disabled={!!activeJobs||awaitingReview} onClick={()=>setConfirm({personId:person.id,kind:'BELT',sourceJobId:photo.job?.jobId})}>{language==='en'?'Change only the belt (1 generation)':'只更換腰帶（另計 1 次）'}</Button>}

</div>)}</Panel>}))}</div>{t(message&&<Notice>{t(message)}</Notice>)}<div className="mt-8 flex max-w-full flex-wrap gap-3 sm:relative sm:left-1/2 sm:w-max sm:max-w-[calc(100vw-40px)] sm:-translate-x-1/2 sm:flex-nowrap sm:gap-2 md:max-w-[calc(100vw-80px)] lg:gap-3 [&>a]:max-w-full [&>button]:max-w-full sm:[&>a]:shrink-0 sm:[&>a]:whitespace-nowrap sm:[&>a]:px-3 sm:[&>a]:text-xs sm:[&>button]:shrink-0 sm:[&>button]:whitespace-nowrap sm:[&>button]:px-3 sm:[&>button]:text-xs lg:[&>a]:px-6 lg:[&>a]:text-sm lg:[&>button]:px-6 lg:[&>button]:text-sm">{t(journey?<><BookingReturn to={returnTo}/>{t(selectionChanged&&<Button style={{borderRadius:0}} variant="primary" disabled={people.some(p=>!p.kimonoId)} onClick={applyAndReturn}>{t("套用搭配並返回預約")}</Button>)}</>:<>{t(params.get('from')==='plan-detail'&&<ButtonLink className="flex-row-reverse [&>svg]:rotate-180" to={'/plans/'+plan.id+'?'+new URLSearchParams([...selectionQuery(plan,people),['from','catalog'],...(params.get('city')?[['city',params.get('city')!] as [string,string]]:[])])}>{t("返回方案詳情")}</ButtonLink>)}<ButtonLink primary state={{freshBooking:true}} onClick={carrySelection} to={'/booking?'+bookingQuery}>{t("跳過或帶入搭配，直接預約")}</ButtonLink></>)}<Button disabled={people.some(p=>!p.kimonoId)||!auth.user?.emailVerified||!backend.capabilities.looks} onClick={saveLook}>{t("加入造型收藏")}</Button><ButtonLink to={generationsPath}>{t("我的生成圖")}</ButtonLink></div><MemberAccessNotice feature="加入造型收藏與查看我的生成圖" returnTo={memberReturnTo} onNavigate={rememberMemberSelection}/><p className="mt-5 text-xs leading-7 text-muted">{t("每位會員每天可在網站生成 5 次 AI 圖片，於日本午夜重設。")}{t(backend.capabilities.mcp?'MCP 另有每日 3 次額度，圖片於當天日本午夜到期。':'MCP 試穿尚未開放。')}{!edits.data.enabled&&(language==='en'?'Scene and belt editing are undergoing image-quality improvements. ':'場景與獨立換腰帶品質調整中，暫未開放。')}{t("上傳與格式檢查不扣次數；確認生成先暫占 1 次，成功保存才扣次，確認失敗則釋放。結果不明維持暫占，查明後再結算，不自動重送。網站生成圖完成起保存 7 天。原始照片、生成圖與收藏可分別刪除，互不影響。")}</p><Modal title={t("確認本次生成")} open={!!confirm} onClose={()=>!busy&&setConfirm(null)}>{confirm&&<div className="mb-5 grid grid-cols-2 gap-3"><figure><img src={confirm.kind==='TRY_ON'?photos[confirm.personId]?.preview:confirmSource?.imageUrl??confirmSource?.resultUrl} alt={confirm.kind==='TRY_ON'?t('本次生成的人物原圖'):(language==='en'?'Source generated image':'來源生成圖')} className="h-40 w-full object-contain"/><figcaption className="mt-2 text-xs">{confirm.kind==='TRY_ON'?t('人物原圖'):(language==='en'?'Source generated image':'來源生成圖')}</figcaption></figure><figure><img src={confirm.kind==='TRY_ON'?selectedReference(people.find(p=>p.id===confirm.personId)!)??undefined:editReference(confirm.personId,confirm.kind,confirm.sceneId)} alt={confirm.kind==='SCENE'?(language==='en'?'Scene reference for this generation':'本次生成的場景素材'):confirm.kind==='BELT'?(language==='en'?'Belt reference for this generation':'本次生成的腰帶素材'):t('本次生成的和服與腰帶素材')} className="h-40 w-full object-contain"/><figcaption className="mt-2 text-xs">{confirm.kind==='TRY_ON'?t('和服與腰帶素材'):confirm.kind==='SCENE'?(language==='en'?'Scene reference':'場景素材'):(language==='en'?'Belt reference':'腰帶素材')}</figcaption></figure></div>}<p className="text-sm leading-8">{t("將為")}{t(people.find(p=>p.id===confirm?.personId)?.role==='FEMALE'?'女生':'男生')}{t("建立一個")}{t(confirm?.kind==='SCENE'?'場景':confirm?.kind==='BELT'?(language==='en'?'belt edit':'獨立換腰帶'):'試穿')}{t("任務，先暫占 1 次網站額度，成功保存圖片後才正式扣次；確認失敗會釋放，結果不明則維持暫占。")}</p><p className="mt-3 text-sm leading-7 text-muted">{t(aiImageNotice(confirm?.kind))} {t(tryOnLimitNotice)}</p><p className="mt-3 text-sm text-muted">{t("本次暫占：1 次 · 剩餘可用額度：")}{t(usage.data.website?.remaining??usage.data.websiteRemaining??'由後端查核')}</p>{t(usage.data.website&&<p className="mt-2 text-xs text-muted">{t("今日已扣")} {t(usage.data.website.used)} {t("次 · 暫占")} {t(usage.data.website.reserved)} {t("次 · 上限")} {t(usage.data.website.limit)} {t("次")}</p>)}<Button variant="primary" className="mt-6" disabled={busy||usage.loading||!!usage.error} onClick={generate}>{t(busy?'提交中…':'同意並開始生成')}</Button></Modal></div></Container>
}
