import { money } from '../lib/domain'
import type { SavedLook } from '../lib/savedLooks'

export function SavedLookDetails({ look }: { look: SavedLook }) {
  return <>
    {look.images.length > 0 && <div className={`grid min-w-0 gap-2 ${look.images.length > 1 ? 'grid-cols-2' : ''}`}>
      {look.images.map((image, i) => <figure className="min-w-0" key={image.url + i}><img src={image.url} alt={image.label} loading="lazy" className="aspect-[4/5] w-full object-contain"/><figcaption className="mt-2 text-[10px] leading-5 text-muted">{image.label}</figcaption></figure>)}
    </div>}
    <h2 className="mt-4 font-serif text-xl">{look.name}</h2>
    <p className="mt-3 text-sm">{look.price === null ? '目前無法計價' : money(look.price)} <span className="text-xs text-muted">搭配小計</span></p>
    {look.priceChanged && <p className="mt-2 text-xs text-vermilion">價格已更新，收藏時為 {money(look.savedPrice)}。</p>}
    {look.details.map(text => <p key={text} className="mt-3 break-words text-sm leading-7 text-muted">{text}</p>)}
    {look.issues.map(text => <p key={text} className="mt-2 text-xs leading-6 text-vermilion">{text}</p>)}
    {look.generations.some(g => g.status !== 'SUCCEEDED') && <p className="mt-3 text-xs leading-6 text-muted">生成圖已到期或移除，和服與腰帶收藏仍保留。</p>}
    {look.images.some(i => i.kind === 'CATALOG') && <p className="mt-3 text-xs leading-6 text-muted">預製穿搭示意依所選和服與腰帶對應；未加選腰帶時使用基本腰帶。</p>}
  </>
}
