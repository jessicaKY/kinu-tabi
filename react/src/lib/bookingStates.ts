export type BookingStateContext={ticketValidUntil?:string;displayStatus?:string}
export function bookingStatus(value?:string,context?:BookingStateContext) {
 const status=context?.displayStatus??value??''
 if(status==='CHECKED_IN'&&context?.ticketValidUntil&&Date.parse(context.ticketValidUntil)<=Date.now())return '已到場、未完成服務'
 if(['CONFIRMED'].includes(status)&&context?.ticketValidUntil&&Date.parse(context.ticketValidUntil)<=Date.now())return '已逾期'
 return ({SERVICE_ENDED:'已到場、未完成服務（已結案）',ATTENDED_UNFINISHED:'已到場、未完成服務',AWAITING_HANDOVER:'待出借',HANDOVER_REVIEW:'待出借・跨日待確認',OVERDUE:'逾期未歸還',PARTIALLY_RETURNED:'部分歸還',CONFIRMED:'預約成立',CHECKED_IN:'已報到',REDEEMED:'已核銷',RENTED:'已核銷',RETURNED:'已核銷',COMPLETED:'已核銷',CANCELLED:'已取消',NO_SHOW:'已逾期',PAYMENT_PENDING:'尚未成立預約'} as Record<string,string>)[status]??status
}
