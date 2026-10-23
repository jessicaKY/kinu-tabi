import { useState } from 'react'
import { money } from '../lib/domain'
import { savedLookImageRows, type SavedLook } from '../lib/savedLooks'

export function SavedLookDetails({ look }: { look: SavedLook }) {
  const [failed, setFailed] = useState<Set<string>>(new Set())
  const rows = savedLookImageRows(look, failed)
  const shown = rows.filter(row => row.image)
  return <>
    {shown.length > 0 && <div className={`grid min-w-0 gap-2 ${shown.length > 1 ? 'grid-cols-2' : ''}`}>
      {rows.map(({person, image}) => image && <figure className="min-w-0" key={person.id}><img src={image.url} alt={image.label} loading="lazy" onError={() => setFailed(previous => new Set(previous).add(image.url))} className="aspect-[4/5] w-full object-contain"/><figcaption className="mt-2 text-[10px] leading-5 text-muted">{person.role === 'FEMALE' ? '女生' : '男生'} · {image.label}</figcaption></figure>)}
    </div>}
    {rows.some(row => row.catalog) && <div className="mt-3 flex flex-wrap gap-3 text-xs text-muted">{rows.map(({person,catalog}) => catalog && <a key={person.id} href={catalog.url} target="_blank" rel="noopener noreferrer" className="underline">查看原商品圖 · {person.role === 'FEMALE' ? '女生' : '男生'}</a>)}</div>}
    <h2 className="mt-4 font-serif text-xl">{look.name}</h2>
    <p className="mt-3 text-sm">{look.price === null ? '目前無法計價' : money(look.price)} <span className="text-xs text-muted">搭配小計</span></p>
    {look.priceChanged && <p className="mt-2 text-xs text-vermilion">價格已更新，收藏時為 {money(look.savedPrice)}。</p>}
    {look.details.map(text => <p key={text} className="mt-3 break-words text-sm leading-7 text-muted">{text}</p>)}
    {look.issues.map(text => <p key={text} className="mt-2 text-xs leading-6 text-vermilion">{text}</p>)}
    {look.generations.some(g => g.status !== 'SUCCEEDED') && <p className="mt-3 text-xs leading-6 text-muted">生成圖已到期或移除，和服與腰帶收藏仍保留。</p>}
    {look.images.some(i => i.kind === 'CATALOG') && <p className="mt-3 text-xs leading-6 text-muted">預製穿搭示意依所選和服與腰帶對應；未加選腰帶時使用基本腰帶。</p>}
  </>
}
