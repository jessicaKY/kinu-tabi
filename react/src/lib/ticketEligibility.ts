// The API decides payment eligibility from verified collection records.
export function canUseTicket(booking?: {status?: string; ticketEligible?: boolean;ticketValidUntil?:string} | null) {
  return booking?.ticketEligible === true && ['CONFIRMED','CHECKED_IN'].includes(booking.status ?? '') && (!booking.ticketValidUntil||Date.parse(booking.ticketValidUntil)>Date.now())
}

export function redemptionCredential(code:string,qr:string) {
  if(code) return /^[0-9]{6}$/.test(code)?{redemptionCode:code}:null
  return qr.trim()?{qrPayload:qr.trim()}:null
}
