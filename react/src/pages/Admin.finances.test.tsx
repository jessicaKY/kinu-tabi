import {describe,it,expect,vi,beforeEach} from 'vitest'
import {renderToStaticMarkup} from 'react-dom/server'
import {MemoryRouter,Routes,Route} from 'react-router-dom'
import {writeFileSync,mkdirSync} from 'node:fs'
import {resolve} from 'node:path'
const state=vi.hoisted(()=>({rows:[] as unknown[],paths:[] as string[]}))
vi.mock('../lib/auth',()=>({useAuth:()=>({user:{uid:'fixture',emailVerified:true},token:async()=>'',logout:async()=>{}})}))
vi.mock('../lib/api',()=>({apiConfigured:true,request:vi.fn(()=>{throw Error('No requests allowed')}),unwrap:(v:unknown)=>v,actionKey:()=>''}))
vi.mock('../lib/hooks',()=>({useBackend:()=>({capabilities:{}}),usePrivateResource:(path:string)=>{state.paths.push(path);return {data:state.rows,loading:false,error:'',reload:()=>{}}}}))
vi.mock('../lib/i18n',()=>({useTranslation:()=> (v:unknown)=>v,displayLocale:()=> 'zh-TW'}))
vi.mock('./Account',()=>({MemberNotice:()=>null}))
import {Admin} from './Admin'
const finance={captureStatus:'CAPTURED',capturedAmount:15300,refundedAmount:null,netCapturedAmount:null,settlementStatus:'NOT_CONNECTED'}
const paid={bookingNo:'KB-AUDIT-PAID',orderNo:'KT-AUDIT-PAID',storeName:'東京・淺草',status:'REDEEMED',paymentStatus:'PAID',total:15300,finance,refunds:[]}
const refund=(amount=3000)=>({id:'KR-AUDIT',amount,currency:'TWD',status:'SUCCEEDED',is_captured:true})
const examples=[paid,{...paid,bookingNo:'KB-AUDIT-PARTIAL',paymentStatus:'PARTIALLY_REFUNDED',refunds:[refund()]},{...paid,bookingNo:'KB-AUDIT-VOID',status:'CANCELLED',paymentStatus:'REFUNDED',finance:{...finance,captureStatus:'AUTHORIZED',capturedAmount:0},refunds:[{...refund(15300),is_captured:false}]},{...paid,bookingNo:'KB-AUDIT-FAILED',paymentStatus:'FAILED',finance:{...finance,capturedAmount:0}}]
const sections=['bookings','orders','checkin','inventory','rentals','slots','catalog','refunds']
const out=process.env.KINU_AUDIT_OUTPUT
function render(section:string,detail=''){
 const html=renderToStaticMarkup(<MemoryRouter initialEntries={['/admin/'+section+detail]}><Routes><Route path="/admin/:section/:recordId?" element={<Admin/>}/></Routes></MemoryRouter>)
 if(out){mkdirSync(out,{recursive:true});writeFileSync(resolve(out,section+(detail?'-detail':'')+'.html'),html)}
 return {html,text:html.replace(/<[^>]*>/g,'').replace(/&amp;/g,'&')}
}
beforeEach(()=>{state.paths=[];state.rows=examples})
describe('all eight real workspace components use the same payment copy',()=>{
 for(const section of sections)it(section,()=>{
  if(section==='inventory')state.rows=[{inventoryId:'unit',resourceId:'kimono',name:'測試款式',storeId:'store-tokyo-asakusa',storeName:'東京・淺草',imageUrl:'',gender:'FEMALE',kind:'KIMONO',status:'AVAILABLE',availability:'AVAILABLE',allocations:[],reservations:[],rentals:[],audits:[]}]
  if(section==='slots')state.rows=[{slotId:'slot',storeId:'store-tokyo-asakusa',status:'OPEN',capacity:6,remaining:4,photographyCapacity:2,photographyRemaining:1,isActive:true}]
  if(section==='catalog')state.rows=[{id:'plan',name:'測試方案',priceTwd:15300,isActive:true,photographyRefundAmount:3000}]
  const {text,html}=render(section)
  for(const old of ['已退回 待查核','扣款扣除退款','元／淨請款','商家收款入帳：',' · PAID',' · REFUNDED',' · PARTIALLY_REFUNDED'])expect(text).not.toContain(old)
  for(const route of sections)expect(html).toContain('/admin/'+route)
  if(['inventory','slots','catalog'].includes(section)){
   expect(text).not.toContain('付款狀態：');expect(text).not.toContain('已扣款')
  }else{
   expect(text).toContain('付款狀態：部分退款')
   expect(text).toContain('已扣款 15,300 元／已退款 3,000 元')
   if(section!=='refunds'){
    expect(text).toContain('付款狀態：已付款');expect(text).toContain('已扣款 15,300 元')
    expect(text).toContain('付款狀態：付款失敗');expect(text).toContain('已扣款 0 元')
   }
   if(section!=='bookings'){expect(text).toContain('付款狀態：授權已取消');expect(text).toContain('已扣款 0 元／授權已取消')}
  }
  expect(state.paths.some(p=>p.startsWith('/api/admin/'))).toBe(true)
 })
 it('booking detail uses the same authorization cancellation summary',()=>{
  state.rows=[examples[2]];const {text}=render('bookings','/KB-AUDIT-VOID');expect(text).toContain('付款狀態：授權已取消');expect(text).toContain('已扣款 0 元／授權已取消');expect(text).not.toContain('扣款扣除退款')
 })
})
