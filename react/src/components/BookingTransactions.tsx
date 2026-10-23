import { useTranslation } from '../lib/i18n'
import { money, paymentLabel, paymentExplanation } from '../lib/domain'
import { refundPresentation } from '../lib/refundPresentation'

export type RefundSummary={id:string;amount:number;currency:string;status:string;isCaptured?:boolean|null;is_captured?:boolean|null}
export type TransactionSummary={status?:string;total?:number;paymentStatus?:string;finance?:{captureStatus?:string;capturedAmount:number|null;refundedAmount:number|null;netCapturedAmount:number|null;settlementStatus:string};refunds?:RefundSummary[];cancellations?:{kind:string;reason:string;amount:number}[];notifications?:{kind:string;status:string}[]}
export const bookingStatus=(value?:string)=>({PAYMENT_PENDING:'付款處理中',CONFIRMED:'預約成立',CHECKED_IN:'已報到',REDEEMED:'已核銷',RENTED:'出借中',RETURNED:'已歸還、待整備',COMPLETED:'已完成',CANCELLED:'已取消',NO_SHOW:'未到場'}[value??'']??value??'')

export function BookingTransactions({value}: {value:TransactionSummary}){
  const t = useTranslation()
  const payment = paymentLabel(value.paymentStatus,value)

 if(value.total===undefined&&!value.paymentStatus&&!value.refunds?.length&&!value.cancellations?.length&&!value.notifications?.length)return null
 return <div className="mt-6 space-y-3 border-t border-line pt-5 text-sm leading-7">
  {t(value.total!==undefined&&<p>{t("訂單總額：")}{t(money(value.total))}</p>)}
  {t(typeof value.finance?.capturedAmount==='number'&&value.finance.capturedAmount>0&&!!value.refunds?.length&&<p>{t("原付款金額：")}{t(money(value.finance.capturedAmount))}</p>)}
  {t(value.paymentStatus&&<p>{t("付款狀態：")}{t(payment)}</p>)}
  {paymentExplanation(value.paymentStatus,value)&&<p className="text-xs leading-7 text-muted">{t(paymentExplanation(value.paymentStatus,value))}</p>}
  {value.finance&&<><p className="text-xs leading-7 text-muted">{t('請款進度：')}{t(value.finance.captureStatus==='CAPTURED'?'已請款':value.finance.captureStatus==='AUTHORIZED'?'待請款':value.finance.captureStatus==='VOIDED'?'已取消請款':'待查核')}{typeof value.finance.capturedAmount==='number'&&<> · {t('已請款金額：')}{money(value.finance.capturedAmount)}</>}</p><p className="text-xs leading-7 text-muted">{t('商家撥款：尚未接入銀行對帳資料，入帳狀態待確認。')}</p></>}
  {t(value.refunds?.map(r=>{const display=refundPresentation(r,value.finance?.capturedAmount);return <div key={r.id}><p>{t(display.amountLabel)}{t(money(r.amount))} · {t(display.label)}</p><p className="text-xs text-muted">{t(display.notice)}</p><p className="break-all text-xs text-muted">{t("處理編號：")}{t(r.id)}</p></div>}))}
  {t(value.cancellations?.map((c,i)=><p key={i}>{c.kind==='MEMBER'?<>{t('已取消預約')}{c.reason&&c.reason!=='會員取消預約'&&<>：{t(c.reason)}</>}</>:<>{t(c.kind==='WEATHER'?'攝影取消':c.kind==='MERCHANT'?'商家取消':'會員取消')}：{t(c.reason)}</>}{t(c.amount===0&&value.finance?.capturedAmount!==0?'（依政策不退款）':'')}</p>))}
  {t(!!value.notifications?.length&&<p className="text-xs text-muted">{t("通知 Email：")}{t(value.notifications.every(n=>n.status==='SENT')?'已寄出':value.notifications.some(n=>n.status==='REVIEW_REQUIRED')?'寄送結果待查核':'尚未寄出／等待寄信服務設定')}</p>)}
 </div>
}
