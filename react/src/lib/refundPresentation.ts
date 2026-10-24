export type RefundRecord = { status:string; isCaptured?:boolean|null; is_captured?:boolean|null }

// Three public money states; retain the actual void/refund distinction in details.
export function refundPresentation(refund:RefundRecord, capturedAmount?:number|null) {
  const captured=typeof refund.is_captured==='boolean'?refund.is_captured:typeof refund.isCaptured==='boolean'?refund.isCaptured:typeof capturedAmount==='number'?capturedAmount>0:null
  const complete=refund.status==='SUCCEEDED'
  return {
    label:complete?'已退款':'退款處理中',
    amountLabel:'退款金額：',
    notice:complete?(captured===false?'本筆以撤銷授權完成，沒有另外一筆退款；信用卡額度解除時間依銀行而定。':captured===true?'本次退款作業已確認完成；實際入帳時間依發卡銀行而定。':'本次款項處理已確認完成；實際入帳或額度解除時間依銀行而定。')
      :refund.status==='FAILED'?'退款尚未完成，需由客服查核處理；已取消的票券不會恢復。':'本次退款仍在處理，請勿重複申請。',
  }
}
