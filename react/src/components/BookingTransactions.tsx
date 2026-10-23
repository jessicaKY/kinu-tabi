import { useTranslation } from '../lib/i18n'
import { money, paymentLabel } from '../lib/domain'

export type RefundSummary={id:string;amount:number;currency:string;status:string;isCaptured?:boolean|null}
export type TransactionSummary={total?:number;paymentStatus?:string;finance?:{capturedAmount:number|null;refundedAmount:number|null;netCapturedAmount:number|null;settlementStatus:string};refunds?:RefundSummary[];cancellations?:{kind:string;reason:string;amount:number}[];notifications?:{kind:string;status:string}[]}
export const bookingStatus=(value?:string)=>({CONFIRMED:'預約成立',CHECKED_IN:'已報到',REDEEMED:'已核銷',RENTED:'出借中',RETURNED:'已歸還、待整備',COMPLETED:'已完成',CANCELLED:'已取消',NO_SHOW:'未到場'}[value??'']??value??'')
export const refundStatus=(value:string)=>({REQUESTED:'待授權人員處理',PROCESSING:'已送出、銀行查核中',SUCCEEDED:'已完成',FAILED:'未成功，待人員處理',REVIEW_REQUIRED:'結果待查核，請勿重複退款'}[value]??value)

export function BookingTransactions({value}: {value:TransactionSummary}){
  const t = useTranslation()

 if(value.total===undefined&&!value.paymentStatus&&!value.refunds?.length&&!value.cancellations?.length&&!value.notifications?.length)return null
 return <div className="mt-6 space-y-3 border-t border-line pt-5 text-sm leading-7">
  {t(value.total!==undefined&&<p>{t("訂單總額：")}{t(money(value.total))}</p>)}
  {t(value.paymentStatus&&<p>{t("付款狀態：")}{t(paymentLabel(value.paymentStatus))}</p>)}
  {t(value.refunds?.map(r=><div key={r.id}><p>{t("退款金額：")}{t(money(r.amount))} · {t(refundStatus(r.status))}</p><p className="break-all text-xs text-muted">{t("退款編號：")}{t(r.id)}</p></div>))}
  {t(value.cancellations?.map((c,i)=><p key={i}>{t(c.kind==='WEATHER'?'攝影取消':c.kind==='MERCHANT'?'商家取消':'會員取消')}：{t(c.reason)}{t(c.amount===0?'（依政策不退款）':'')}</p>))}
  {t(!!value.notifications?.length&&<p className="text-xs text-muted">{t("通知 Email：")}{t(value.notifications.every(n=>n.status==='SENT')?'已寄出':value.notifications.some(n=>n.status==='REVIEW_REQUIRED')?'寄送結果待查核':'尚未寄出／等待寄信服務設定')}</p>)}
 </div>
}
