import { useState } from 'react'
import { neutralModels, outfitFor, outfitPreviews, outfitImage, outfitVariant } from '../lib/outfitPreviews'
import type { Kimono, Participant } from '../lib/domain'

export function OutfitPreview({ people, activeId, previewId, kimonos, onOutfit }: {
  people: Participant[]
  activeId: string
  previewId: string
  kimonos: Kimono[]
  onOutfit: (id: string) => void
}) {
  const person = people.find(p => p.id === activeId) ?? people[0]
  const preview = outfitFor(person.role, previewId || person.kimonoId)
  const garment = kimonos.find(k => k.id === person.kimonoId && k.gender === person.role)
  const selectedId = previewId || person.kimonoId
  const variant = outfitVariant(person.role, selectedId, person.beltId, garment)
  const source = selectedId ? outfitImage(person.role, selectedId, person.beltId, garment) : neutralModels[person.role]
  const [failedSource, setFailedSource] = useState('')
  const label = person.role === 'FEMALE' ? '女生' : '男生'
  const name = preview?.name ?? garment?.name ?? label + '素色預設人物'
  return <section aria-label="預製穿搭預覽" className="min-w-0">
    <div className="flex aspect-[4/5] items-center justify-center border border-line bg-white">
      {source && failedSource !== source ? <img key={source} src={source} alt={name + '預製穿搭預覽' + (variant ? ' · ' + variant.beltName : '')} width={1122} height={1402} onError={() => setFailedSource(source)} className="h-full w-full object-contain"/> : <p role="status" className="p-6 text-center text-sm text-muted">{source ? '預覽圖片暫時無法載入，請重新整理。' : '此款尚無對應穿搭圖，請先參考款式名稱。'}</p>}
    </div>
    <p aria-live="polite" className="mt-3 text-sm">{name}</p>
    <div className="mt-4 grid grid-cols-4 gap-2" aria-label={label + '預製和服款式'}>
      <button type="button" aria-pressed={!preview && !garment} onClick={() => onOutfit('')} className={`min-w-0 border p-1 text-xs ${!preview && !garment ? 'border-ink' : 'border-line'}`}><img src={neutralModels[person.role]} alt="" className="aspect-[4/5] w-full object-contain"/><span className="block py-2">未選款</span></button>
      {outfitPreviews.filter(item => item.role === person.role).map(item => {const image = outfitImage(person.role, item.id, person.beltId, kimonos.find(k => k.id === item.id));return <button key={item.id} type="button" aria-label={'預覽' + item.name} aria-pressed={preview?.id === item.id} onClick={() => onOutfit(item.id)} className={`min-w-0 border p-1 text-xs ${preview?.id === item.id ? 'border-ink' : 'border-line'}`}>{image && <img src={image} alt="" loading="lazy" className="aspect-[4/5] w-full object-contain"/>}<span className="block py-2 leading-5">{item.name}</span></button>})}
    </div>
    <p className="mt-3 text-xs leading-6 text-muted">預製穿搭示意，非即時 AI 試穿。{selectedId && person.role === 'FEMALE' ? variant ? `目前搭配：${variant.beltName}。選擇腰帶會切換對應圖片；不加選時使用基本腰帶，不會自動加購。` : '此款腰帶搭配尚無對應圖片，不顯示其他搭配代替。' : selectedId ? '男生腰帶為整套著裝的一部分，無可選配件。' : '未選款時顯示素色人物，不代表已選擇可預約商品。'}</p>
    {preview && !kimonos.some(k => k.id === preview.id) && <p role="status" className="mt-3 border border-line p-3 text-xs leading-6">此新款目前可預覽，尚未開放預約；預約時請選擇已上架款式。</p>}
  </section>
}
