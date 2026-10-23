export type RefundRecord = { status:string; isCaptured?:boolean|null; is_captured?:boolean|null }

// The API uses is_captured. Keep support for the older client-side spelling.
// A void releases a card hold; it must never be described as money refunded.
export function refundPresentation(refund:RefundRecord, capturedAmount?:number|null) {
  const captured = typeof refund.is_captured==='boolean' ? refund.is_captured
    : typeof refund.isCaptured==='boolean' ? refund.isCaptured
    : typeof capturedAmount==='number' ? capturedAmount>0 : null
  const complete=refund.status==='SUCCEEDED'
  const failed=refund.status==='FAILED'
  if(captured===false) return {
    label:complete?'已取消未扣款':failed?'取消未完成':'取消處理中',
    amountLabel:'取消金額：',
    notice:complete?'本筆未扣款；若信用卡額度仍被占用，將由銀行解除，沒有另外一筆退款。'
      :failed?'取消尚未完成，請聯絡客服確認。':'正在取消本筆未扣款的交易。',
  }
  if(captured===null) return {
    label:'款項確認中', amountLabel:'待處理金額：',
    notice:'正在確認本筆款項是退款或解除信用卡額度，請勿重複申請。',
  }
  return {
    label:complete?'退款完成':failed?'退款未完成':'退款處理中',
    amountLabel:'退款金額：',
    notice:complete?'本次退款作業已完成，將退回原付款信用卡；實際入帳時間依發卡銀行而定。'
      :failed?'本次退款尚未完成，請聯絡客服確認。'
      :refund.status==='REVIEW_REQUIRED'?'本次退款結果確認中，請勿重複申請。':'正在辦理本次退款，將退回原付款信用卡。',
  }
}
