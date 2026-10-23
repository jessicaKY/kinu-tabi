// The API decides payment eligibility from verified collection records.
export function canUseTicket(booking?: {status?: string; ticketEligible?: boolean} | null) {
  return booking?.ticketEligible === true && ['CONFIRMED','CHECKED_IN'].includes(booking.status ?? '')
}

export function redemptionCredential(code:string,qr:string) {
  if(code) return /^[0-9]{6}$/.test(code)?{redemptionCode:code}:null
  return qr.trim()?{qrPayload:qr.trim()}:null
}
