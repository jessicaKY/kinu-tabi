export type RefundRecord = { status:string; amount?:number; isCaptured?:boolean|null; is_captured?:boolean|null }
export type MoneyContext = {status?:string;paymentStatus?:string;total?:number;refunds?:RefundRecord[];finance?:{captureStatus?:string;capturedAmount:number|null;refundedAmount?:number|null;netCapturedAmount?:number|null;settlementStatus?:string}}

// Provider fields remain unchanged. All pages interpret the same verified evidence.
export function refundCaptured(refund:RefundRecord) {
  return typeof refund.is_captured==='boolean'?refund.is_captured:typeof refund.isCaptured==='boolean'?refund.isCaptured:null
}
export function refundPresentation(refund:RefundRecord, _capturedAmount?:number|null) {
  const captured=refundCaptured(refund), complete=refund.status==='SUCCEEDED', voided=captured===false
  const subject=voided?'取消授權':'退款'
  return {
    label:complete?(voided?'授權已取消':captured===true?'已退款':'款項處理已完成'):
      refund.status==='FAILED'?subject+'失敗':['REQUESTED','PROCESSING'].includes(refund.status)?subject+'處理中':subject+'結果確認中',
    amountLabel:voided?'取消授權金額：':captured===true?'退款金額：':'款項處理金額：',
    notice:complete?(voided?'本筆以撤銷授權完成，沒有另外一筆退款；信用卡額度解除時間依銀行而定。':captured===true?'本次退款作業已確認完成；實際入帳時間依發卡銀行而定。':'款項處理已完成，退款或取消授權的類型仍待查核。')
      :refund.status==='FAILED'?'款項處理未完成，請聯絡客服；請勿重複操作。':'款項仍在處理或查核中，請勿重複申請。',
  }
}
export function paymentDisplayLabel(status?:string, value?:MoneyContext):string {
  const refunds=value?.refunds??[]
  const incomplete=refunds.filter(r=>r.status!=='SUCCEEDED')
  if(incomplete.length){
    const onlyVoids=incomplete.every(r=>refundCaptured(r)===false),subject=onlyVoids?'取消授權':'退款'
    if(incomplete.some(r=>!['REQUESTED','PROCESSING','FAILED'].includes(r.status)))return subject+'結果確認中'
    if(incomplete.some(r=>['REQUESTED','PROCESSING'].includes(r.status)))return subject+'處理中'
    return subject+'失敗'
  }
  if(refunds.length){
    if(refunds.some(r=>refundCaptured(r)===null))return '款項處理已完成'
    if(refunds.every(r=>refundCaptured(r)===false))return status==='PARTIALLY_REFUNDED'?'部分授權已取消':'授權已取消（未扣款）'
    return status==='PARTIALLY_REFUNDED'?'部分退款':'已全額退款'
  }
  if(status==='FAILED')return value?.finance?.capturedAmount===0?'付款失敗（未扣款）':'付款結果確認中'
  return ({VOIDED:'授權已取消（未扣款）',REFUNDED:'已全額退款',PARTIALLY_REFUNDED:'部分退款',REFUND_REQUIRED:'退款處理中',AUTHORIZED:'已授權，尚未請款',PAID:'已付款',PAYMENT_PENDING:'付款結果確認中',REVIEW_REQUIRED:'付款結果確認中',FAILED:'付款失敗',UNPAID:'待付款'} as Record<string,string>)[status??'']??(status?'付款結果確認中':'')
}
export function paymentDisplayExplanation(status?:string,value?:MoneyContext):string {
  if(value?.status==='CANCELLED'||value?.refunds?.length)return ''
  const booked=['CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','COMPLETED'].includes(value?.status??'')
  if(status==='AUTHORIZED')return booked?'付款授權已確認，預約已成立；尚未請款。':'付款授權已確認，尚未請款；預約是否成立請以預約狀態為準。'
  if(status==='PAID')return booked?'付款已確認，預約已成立。':'付款已確認；預約是否成立請以預約狀態為準。'
  return ['PAYMENT_PENDING','REVIEW_REQUIRED'].includes(status??'')?'付款結果確認中，請勿重複付款。':''
}
export function financePresentation(value:MoneyContext) {
  const finance=value.finance, refunds=value.refunds
  const captured=typeof finance?.capturedAmount==='number'?finance.capturedAmount:null
  const succeeded=refunds?.filter(r=>r.status==='SUCCEEDED')
  // Explicit per-refund capture evidence is required. A historical 0 is not proof of a void.
  const known=succeeded!==undefined&&succeeded.every(r=>refundCaptured(r)!==null&&(refundCaptured(r)===false||typeof r.amount==='number'))
  let refunded=known?succeeded.reduce((sum,r)=>sum+(refundCaptured(r)===true?r.amount!:0),0):succeeded!==undefined?null:finance?.refundedAmount??null
  // A completed refund status without its records is incomplete evidence, even if an API returns zero.
  if(!refunds?.length&&['REFUNDED','PARTIALLY_REFUNDED'].includes(value.paymentStatus??''))refunded=null
  const label=paymentDisplayLabel(value.paymentStatus,value)
  const fullyVoided=label==='授權已取消（未扣款）'&&(captured===0||captured===null)
  const captureLabel=fullyVoided?'已取消授權':finance?.captureStatus==='CAPTURED'?'已請款':finance?.captureStatus==='AUTHORIZED'?'尚未請款':finance?.captureStatus==='VOIDED'?'已取消授權':'待查核'
  return {capturedAmount:captured,refundedAmount:refunded,netCapturedAmount:captured!==null&&refunded!==null&&captured>=refunded?captured-refunded:null,captureLabel}
}

export type FinanceSummaryItem = {label:string;amount?:number}
export function financeSummaryItems(value:MoneyContext):FinanceSummaryItem[] {
  const f=financePresentation(value), refunds=value.refunds??[]
  const items:FinanceSummaryItem[]=[]
  if(f.refundedAmount!==null&&f.refundedAmount>0)items.push({label:'已退款金額：',amount:f.refundedAmount})
  const requests=refunds.filter(r=>r.status!=='SUCCEEDED'&&refundCaptured(r)===true)
  if(requests.length&&requests.every(r=>typeof r.amount==='number'))items.push({label:'申請退款金額：',amount:requests.reduce((sum,r)=>sum+r.amount!,0)})
  return items
}
