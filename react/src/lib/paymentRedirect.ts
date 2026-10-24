// Only accept the provider's HTTPS redirect; never consume callback query status as success.
export function tappayPaymentUrl(value?: string | null): string | null {
  if (!value || value.length > 4096 || /[\s\\]/.test(value)) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password || (url.port && url.port !== '443')) return null
    if (url.hostname !== 'tappaysdk.com' && !url.hostname.endsWith('.tappaysdk.com')) return null
    return url.href
  } catch { return null }
}

export type PaymentRedirectPhase = 'redirecting' | 'interrupted' | 'checking'
export type RedirectOrder = { orderNo: string; paymentStatus: string; paymentUrl?: string | null }
export type PaymentRedirectRuntime = {
  attempted: (orderNo: string) => boolean
  recordAttempt: (orderNo: string) => void
  navigate: (url: string) => void
  schedule: (callback: () => void) => () => void
}

// One automatic attempt per order. Reload/back can continue the same transaction manually.
// Provider return parameters only suppress another redirect; they never establish payment success.
export function beginPaymentRedirect(order: RedirectOrder, returned: boolean, retry: boolean,
  runtime: PaymentRedirectRuntime, update: (phase: PaymentRedirectPhase) => void): () => void {
  const target = tappayPaymentUrl(order.paymentUrl)
  if (returned || order.paymentStatus !== 'PAYMENT_PENDING' || !target) {
    update('checking'); return () => {}
  }
  if (!retry && runtime.attempted(order.orderNo)) {
    update('interrupted'); return () => {}
  }
  runtime.recordAttempt(order.orderNo)
  update('redirecting')
  const cancel = runtime.schedule(() => update('interrupted'))
  try { runtime.navigate(target) } catch { cancel(); update('interrupted') }
  return cancel
}
