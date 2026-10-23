import { useTranslation } from '../lib/i18n'
import { useState } from 'react'
import { Button, Check, Field, inputClass } from './ui'
import { request } from '../lib/api'
import { useAuth } from '../lib/auth'

export function CatalogEditor({category,row,onSaved}: {category:string;row:{id?:string;name?:string;priceTwd?:number|null;isActive?:boolean;photographyRefundAmount?:number;bookingMode?:string};onSaved:()=>void}){
  const t = useTranslation()

 const auth=useAuth();const[name,setName]=useState(row.name??'');const[price,setPrice]=useState(String(row.priceTwd??''));const[photo,setPhoto]=useState(String(row.photographyRefundAmount??0));const[active,setActive]=useState(row.isActive??true);const[busy,setBusy]=useState(false);const[message,setMessage]=useState('')
 const priced=['plans','accessories','photography-options'].includes(category)&&row.bookingMode!=='ON_SITE_ONLY'
 async function save(){setBusy(true);try{await request('/api/admin/catalog/'+category+'/'+encodeURIComponent(row.id??''),{method:'PATCH',token:await auth.token(),body:{name,isActive:active,...(priced?{priceTwd:Number(price)}:{}),...(category==='plans'?{photographyRefundAmount:Number(photo)}:{})}});setMessage('已儲存，既有訂單成交資料維持不變。');onSaved()}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
 return <details className="mt-5 border-t border-line pt-4"><summary className="text-sm">{t("維護此項資料")}</summary><div className="mt-5 grid gap-4"><Field label={t("名稱")}><input className={inputClass} value={name} onChange={e=>setName(e.target.value)}/></Field>{t(priced&&<Field label={t("台幣價格")}><input className={inputClass} type="number" min="0" step="1" value={price} onChange={e=>setPrice(e.target.value)}/></Field>)}{t(category==='plans'&&<Field label={t("方案內含攝影可退金額（台幣）")}><input className={inputClass} type="number" min="0" step="1" value={photo} onChange={e=>setPhoto(e.target.value)}/></Field>)}<Check checked={active} onChange={e=>setActive(e.target.checked)}>{t("啟用／上架")}</Check><div><Button disabled={busy||!name.trim()||(priced&&(!price||!Number.isInteger(Number(price))))} onClick={save}>{t(busy?'儲存中…':'儲存變更')}</Button></div>{t(message&&<p role="status" className="text-sm leading-7">{t(message)}</p>)}</div></details>
}
