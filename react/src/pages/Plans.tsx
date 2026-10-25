import { MemberAccessNotice } from '../components/MemberAccessNotice'
import { useTranslation, matchesTranslatedText } from '../lib/i18n'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Heart } from 'lucide-react'
import { Button, ButtonLink, Container, Empty, Eyebrow, Field, Loading, Notice, PageHeading, Panel, Select, ServiceNotice, inputClass } from '../components/ui'
import { cities } from '../data/catalog'
import { OutfitPreview } from '../components/OutfitPreview'
import { outfitFor, outfitPreviews } from '../lib/outfitPreviews'
import { useBackend } from '../lib/hooks'
import { allowedBelts, reconcileSelection, selectionFromQuery, selectionQuery, useBelts, useKimonos, usePlan, usePlans } from '../lib/catalogApi'
import { apiConfigured, actionKey, request } from '../lib/api'
import { useAuth } from '../lib/auth'
import { estimatePrice, money, planCities, updateParticipant, type Belt, type Kimono, type Participant, type Plan } from '../lib/domain'

export function PlanCard({ plan, query = '' }: { plan: Plan; query?: string }) {
  const t = useTranslation()

  return <article className="group min-w-0 overflow-hidden border border-line bg-paper"><Link to={'/plans/'+plan.id+'?from=catalog'+query} className="block"><div className="relative overflow-hidden"><img src={plan.image} alt={t(plan.name+'和服風格參考')} loading="lazy" className="aspect-[4/4.5] w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]"/><span className="absolute top-3 left-3 bg-paper/90 px-2.5 py-1.5 text-[9px] tracking-wider">{t(plan.kind==='COUPLE'?'兩人方案':'單人方案')} {t("· 統一尺寸")}</span></div><div className="p-5"><Eyebrow>{t(planCities(plan).map(city=>cities[city]??city).join('／'))}</Eyebrow><h3 className="mt-3 font-serif text-lg leading-relaxed">{t(plan.name)}</h3><div className="mt-4 flex items-center justify-between border-t border-line pt-4"><span className="font-display text-lg">{t(money(plan.price))} <small className="font-sans text-[9px] text-muted">{t(!apiConfigured?'示例價':'含稅・示範價')}</small></span><ArrowRight size={17} strokeWidth={1}/></div></div></Link></article>
}

export function Plans() {
  const t = useTranslation()

  const [params,setParams]=useSearchParams()
  const [filtersCleared,setFiltersCleared]=useState(false)
  const city=params.get('city')??'';const party=params.get('party')??'';const keyword=params.get('keyword')??''
  const catalogParams=new URLSearchParams(params)
  // English names are display translations; keep server catalog IDs and Chinese search intact.
  if (/[a-z]/i.test(keyword)) catalogParams.delete('keyword')
  const resource=usePlans('/api/plans?'+catalogParams.toString())
  const [sort,setSort]=useState('default')
  const filtered=resource.data.filter(p=>(!city||planCities(p).includes(city))&&(!keyword||matchesTranslatedText(p.name,keyword))&&(party==='couple'?p.kind==='COUPLE':party==='solo'?p.kind==='SINGLE':true)).sort((a,b)=>sort==='low'?a.price-b.price:sort==='high'?b.price-a.price:0)
  function filter(key:string,value:string) { setFiltersCleared(false);setParams(old=>{const next=new URLSearchParams(old);value?next.set(key,value):next.delete(key);return next}) }
  return <Container><PageHeading eyebrow="FIND YOUR EXPERIENCE" title={t("探索和服方案")} description={t("一座城市，一套和服，一段屬於你的旅程。所有和服統一尺寸；女生可選腰帶，男生無配件。")}/><ServiceNotice/><div className="grid gap-8 lg:grid-cols-[210px_1fr]"><aside className="space-y-6"><Field label={t("旅遊城市")}><Select value={city} onChange={e=>filter('city',e.target.value)}><option value="">{t("所有城市")}</option>{t(Object.entries(cities).map(([v,l])=><option key={v} value={v}>{t(l)}</option>))}</Select></Field><Field label={t("同行對象")}><Select value={party} onChange={e=>filter('party',e.target.value)}><option value="">{t("所有方案")}</option><option value="solo">{t("個人／親友")}</option><option value="couple">{t("情侶（兩人）")}</option></Select></Field><Field label={t("搜尋方案")}><input value={keyword} onChange={e=>filter('keyword',e.target.value)} className={inputClass.replace('rounded-sm', 'rounded-none')} placeholder={t("輸入方案名稱")}/></Field><button type="button" aria-live="polite" onClick={()=>{setParams({});setFiltersCleared(true)}} className="min-h-11 text-xs underline underline-offset-4">{t("清除篩選條件")}{filtersCleared&&!params.toString()&&<span> ✓</span>}</button><div className="border-t border-line pt-5 text-xs leading-7 text-muted">{t("和服比較從收藏中選 2～3 個造型。外拍比較可公開瀏覽。")}</div><Link to="/photography" className="block text-xs underline">{t("查看外拍比較 →")}</Link></aside><section><div className="mb-6 flex items-center justify-between gap-4"><p className="text-xs text-muted">{t(filtered.length)} {t("個方案")}</p><Select aria-label={t("方案排序")} className="max-w-40" value={sort} onChange={e=>setSort(e.target.value)}><option value="default">{t("預設排序")}</option><option value="low">{t("價格由低至高")}</option><option value="high">{t("價格由高至低")}</option></Select></div>{t(resource.loading?<Loading/>:resource.error?<Notice tone="error">{t(resource.error)}<button onClick={resource.reload} className="ml-3 underline">{t("重試")}</button></Notice>:filtered.length?<div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">{t(filtered.map(p=><PlanCard key={p.id} plan={p} query={city?'&city='+encodeURIComponent(city):''}/>))}</div>:<Empty>{t("沒有符合條件的方案，請調整篩選。")}</Empty>)}</section></div></Container>
}

export function GarmentSelection({ participant, kimonos, onChange, roleLocked = false, previewId = '', onPreview }: { participant: Participant; kimonos: Kimono[]; onChange: (patch: Partial<Participant>) => void; roleLocked?: boolean; previewId?: string; onPreview?: (id:string) => void }) {
  const t = useTranslation()

  const available=kimonos.filter(k=>k.gender===participant.role)
  const previews=onPreview?outfitPreviews.filter(item=>item.role===participant.role):[]
  const options=available.map(k=><option key={k.id} value={k.id}>{t(k.name)}</option>)
  return <div className="space-y-5">{t(!roleLocked&&<Field label={t("和服角色")}><Select value={participant.role} onChange={e=>onChange({role:e.target.value as 'FEMALE'|'MALE',kimonoId:'',beltId:null})}><option value="FEMALE">{t("女生和服")}</option><option value="MALE">{t("男生和服")}</option></Select></Field>)}<Field label={t("和服（統一尺寸）")}><Select value={previewId||participant.kimonoId} onChange={e=>{const id=e.target.value;if(onPreview&&outfitFor(participant.role,id))onPreview(id);else onChange({kimonoId:id})}}><option value="">{t("選擇和服款式")}</option>{t(onPreview?previews.map(item=><option key={item.id} value={item.id}>{t(item.name)}</option>):options)}</Select></Field></div>
}

export function BeltSelection({ participant, onChange, belts, plan }: { participant: Participant; onChange: (id: string | null) => void; belts: Belt[]; plan?: Plan }) {
  const t = useTranslation()

  const options=plan?allowedBelts(plan,belts):belts
  return participant.role==='FEMALE'?<Field label={t("腰帶（女生選用）")}><Select aria-label={t("腰帶（女生選用）")} value={participant.beltId??''} onChange={e=>onChange(e.target.value||null)}><option value="">{t("基本腰帶（不加購）")}</option>{t(options.filter(b=>b.category==='BELT').map(b=><option key={b.id} value={b.id}>{t(b.name)} · {t(plan?.includedBeltIds?.includes(b.id)?'方案已含':'+'+money(b.price))}</option>))}</Select></Field>:<p className="border border-line/60 px-4 py-3 text-sm text-muted">{t("男生無可選配件，額外配件費為 0。")}</p>
}

export function PlanDetail() {
  const t = useTranslation()

  const {planId}=useParams();const [params]=useSearchParams();const navigate=useNavigate();const auth=useAuth()
  const resource=usePlan(planId)
  const belts=useBelts();const kimonos=useKimonos();const backend=useBackend()
  const plan=resource.data
  const [people,setPeople]=useState<Participant[]>(plan?selectionFromQuery(plan,params):[])
  const [status,setStatus]=useState('');const [busy,setBusy]=useState(false)
  const [activePreviewPerson,setActivePreviewPerson]=useState('')
  const [previewIds,setPreviewIds]=useState<Record<string,string>>({})
  useEffect(()=>{setPreviewIds({});setActivePreviewPerson('')},[plan?.id,params])
  function previewOutfit(id:string,personId=activePreviewPerson) {
    const person=people.find(p=>p.id===personId)??people[0]
    if(!person)return
    const preview=outfitFor(person.role,id)
    if(id&&!preview)return
    setActivePreviewPerson(person.id)
    setPreviewIds(p=>({...p,[person.id]:id}))
    const bookable=kimonos.data.find(k=>k.id===id&&k.gender===person.role)
    setPeople(p=>updateParticipant(p,person.id,{kimonoId:bookable?.id??'',beltId:id?person.beltId:null}))
  }
  function changeGarment(id:string,patch:Partial<Participant>) {
    setActivePreviewPerson(id)
    setPreviewIds(p=>({...p,[id]:patch.kimonoId??''}))
    setPeople(p=>updateParticipant(p,id,patch))
  }
  useEffect(()=>{setPeople(plan?selectionFromQuery(plan,params):[])},[plan?.id,params])
  useEffect(()=>{if(plan&&!kimonos.loading&&!belts.loading&&!kimonos.error&&!belts.error)setPeople(p=>reconcileSelection(p,plan,kimonos.data,belts.data))},[plan,kimonos.data,belts.data,kimonos.loading,belts.loading])
  async function save() {
    if(!backend.capabilities.looks)return
    if(!auth.user){navigate('/login?returnTo='+encodeURIComponent(location.pathname+location.search));return}
    if(!auth.user.emailVerified){navigate('/verify-email?returnTo='+encodeURIComponent(location.pathname+location.search));return}
    setBusy(true);setStatus('')
    try{await request('/api/looks',{method:'POST',token:await auth.token(),key:actionKey(),body:{planId:plan!.id,participants:people}});setStatus('已保存到你的造型收藏。')}catch(e){setStatus((e as Error).message)}finally{setBusy(false)}
  }
  if(resource.loading)return <Container><Loading/></Container>
  if(resource.error)return <Container><Notice tone="error">{t(resource.error)}</Notice></Container>
  if(!plan)return <Container><PageHeading eyebrow="PLAN NOT FOUND" title={t("找不到這個方案")}/><ButtonLink to="/plans">{t("返回探索")}</ButtonLink></Container>
  if(!people.length)return <Container><Loading/></Container>
  const selection=selectionQuery(plan,people);const city=params.get('city');if(city&&planCities(plan).includes(city))selection.set('city',city);const query=selection.toString()
  return <Container><div className="mb-8 flex gap-3 text-xs text-muted"><Link to="/plans">{t("探索方案")}</Link><span>/</span><span>{t(plan.name)}</span></div><ServiceNotice/>{t((kimonos.error||belts.error)&&<Notice tone="error">{t(kimonos.error||belts.error)}</Notice>)}<div className="grid gap-10 lg:grid-cols-2"><OutfitPreview people={people} activeId={activePreviewPerson} previewId={previewIds[(people.find(p=>p.id===activePreviewPerson)??people[0]).id]??''} kimonos={kimonos.data} onOutfit={id=>previewOutfit(id)}/><div><Eyebrow>{t(planCities(plan).map(city=>cities[city]??city).join('／'))} · {t(plan.kind==='COUPLE'?'FOR TWO':'FOR YOU')}</Eyebrow><h1 className="mt-5 font-serif text-3xl leading-relaxed md:text-4xl">{t(plan.name)}</h1><p className="mt-6 text-sm leading-8 text-muted">{t(plan.description)}</p><p className="mt-7 font-display text-3xl">{t(money(plan.price))} <span className="font-sans text-xs text-muted">{t(!apiConfigured?'示例價':plan.kind==='COUPLE'?'／兩人':'／人')}</span></p><div className="mt-7 border-y border-line py-5 text-sm leading-8"><p>{t("和服：統一尺寸，不需選擇尺寸")}</p><p>{t("人數：")}{t(plan.kind==='COUPLE'?'兩名旅客，兩件和服':'一名旅客')}</p><p>{t(plan.includedServices?.join('、')??'包含服務以方案資料為準')}{t("；歸還時間依所選門市")}</p></div><div className="mt-7 space-y-6">{t(people.map(person=><div key={person.id}><h2 className="mb-3 font-serif text-lg">{t(person.role==='FEMALE'?'女生搭配':'男生搭配')}</h2><GarmentSelection participant={person} kimonos={kimonos.data} roleLocked={plan.kind==='COUPLE'} previewId={previewIds[person.id]} onPreview={id=>previewOutfit(id,person.id)} onChange={patch=>changeGarment(person.id,patch)}/><div className={person.role==='FEMALE'?'mt-6':undefined}><BeltSelection participant={person} plan={plan} belts={belts.data} onChange={beltId=>{setActivePreviewPerson(person.id);setPeople(p=>updateParticipant(p,person.id,{beltId}))}}/></div></div>))}</div>{t(plan.kind==='COUPLE'&&<Notice>{t("AI 試穿頁有「上傳女生照片」與「上傳男生照片」兩個獨立位置。可以不使用 AI，直接預約。")}</Notice>)}<div className="mt-8 flex justify-between border-t border-line pt-6 text-sm"><span>{t(!apiConfigured?'示例搭配總價':'搭配小計')}</span><strong>{t(money(estimatePrice(plan,people,belts.data,false)))}</strong></div><p className="mt-2 text-xs text-muted">{t("付款前由後端重新確認價格、庫存與名額。選擇與收藏不保留商品。")}</p><div className="mt-6 flex flex-wrap gap-3"><ButtonLink primary state={{freshBooking:true}} to={'/booking?'+query}>{t("立即預約")}</ButtonLink><ButtonLink to={'/try-on?'+query+'&from=plan-detail'}>{t("AI 試穿")}</ButtonLink><Button disabled={busy||people.some(p=>!p.kimonoId)||!auth.user?.emailVerified||!backend.capabilities.looks} onClick={save}><Heart size={16}/>{t("收藏")}</Button></div><MemberAccessNotice feature="收藏造型" returnTo={'/plans/'+plan.id+'?'+query}/><MemberAccessNotice feature="上傳照片與 AI 試穿" returnTo={'/try-on?'+query+'&from=plan-detail'}/>{t(status&&<Notice>{t(status)}</Notice>)}<div className="mt-8 border-t border-line pt-5"><Link to={'/photography?'+query+'&from=plan-detail'} className="text-sm underline underline-offset-4">{t("比較外拍服務 →")}</Link></div></div></div></Container>
}
