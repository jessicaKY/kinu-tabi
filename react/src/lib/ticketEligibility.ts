// The API decides payment eligibility from verified collection records.
export function canUseTicket(booking?: {status?: string; ticketEligible?: boolean} | null) {
  return booking?.ticketEligible === true && ['CONFIRMED','CHECKED_IN'].includes(booking.status ?? '')
}
