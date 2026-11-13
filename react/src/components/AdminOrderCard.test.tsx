import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
vi.mock('../lib/i18n', () => ({useTranslation:() => (value:unknown) => value,displayLocale:() => 'zh-TW'}))
import { AdminOrderCard } from './AdminOrderCard'
const row = {bookingNo:'KB1',contact:{name:'王小美'},status:'NO_SHOW',paymentStatus:'PAID',total:22300,inventoryIds:[],refunds:[],guests:[{role:'FEMALE',kimonoName:'白底紫玫瑰和服',beltName:'金韻白花腰帶'},{role:'MALE',kimonoName:'深藍素雅和服'}]}
describe('approved admin order card', () => {
  it('puts the contact and party size in the heading, preserving actions and separate statuses', () => {
    const html=renderToStaticMarkup(<AdminOrderCard row={row} actions={<button>選擇此預約</button>} detail/>)
    expect(html).toMatch(/<h3[^>]*>王小美｜2 位旅客<\/h3>/)
    expect(html).toContain('選擇此預約')
    expect(html).toContain('已逾期')
    expect(html).toContain('已付款')
    expect(html).not.toContain('預約是否成立請以預約狀態為準')
    expect(html).not.toMatch(/>0</)
    expect(html).not.toContain('分配庫存：')
    expect(html).toContain('NT$22,300')
    expect(html).toContain('<details')
  })
  it('does not treat missing refund evidence as no refund or zero', () => {
    const html=renderToStaticMarkup(<AdminOrderCard row={{...row,refunds:undefined}} actions={null}/>)
    expect(html).toContain('退款紀錄待查核')
    expect(html).not.toContain('尚無退款或取消授權紀錄')
  })
  it('retains the distinction between a refund and cancellation of authorization', () => {
    const html=renderToStaticMarkup(<AdminOrderCard row={{...row,status:'CANCELLED',paymentStatus:'REFUNDED',refunds:[{id:'R1',amount:22300,currency:'TWD',status:'SUCCEEDED',isCaptured:false}]}} actions={null}/>)
    expect(html).toContain('授權已取消（未扣款）')
    expect(html).toContain('取消授權金額：')
    expect(html).not.toContain('退款金額：')
  })
})
