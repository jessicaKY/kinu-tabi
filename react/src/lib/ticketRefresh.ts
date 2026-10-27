type ExpiringTicket = { qrPayload: string; qrExpiresAt: string }

// Poll eligibility without blanking a still-valid image. Expiry runs independently
// of the request/render promises, so a slow refresh cannot prolong an old code.
export function startTicketRefresh<T extends ExpiringTicket>(options: {
  fetchTicket: () => Promise<T>
  renderQr: (payload: string) => Promise<string>
  show: (ticket: T, image: string) => void
  hide: () => void
  onError: (error: unknown) => void
}) {
  let active = true
  let refreshTimer: ReturnType<typeof setTimeout> | undefined
  let expiryTimer: ReturnType<typeof setTimeout> | undefined
  let current: { payload: string; image: string } | null = null
  const hide = () => {
    clearTimeout(expiryTimer)
    current = null
    options.hide()
  }
  const load = async () => {
    try {
      const next = await options.fetchTicket()
      if (!active) return
      const expires = Date.parse(next.qrExpiresAt)
      if (!Number.isFinite(expires) || expires <= Date.now()) {
        hide()
        refreshTimer = setTimeout(load, 1000)
        return
      }
      const image = current?.payload === next.qrPayload
        ? current.image : await options.renderQr(next.qrPayload)
      if (!active) return
      if (expires > Date.now()) {
        current = { payload: next.qrPayload, image }
        options.show(next, image)
        clearTimeout(expiryTimer)
        expiryTimer = setTimeout(hide, expires - Date.now())
      } else {
        hide()
      }
      refreshTimer = setTimeout(load, Math.max(1000, Math.min(30000, expires - Date.now())))
    } catch (error) {
      if (!active) return
      hide()
      options.onError(error)
    }
  }
  void load()
  return () => {
    active = false
    clearTimeout(refreshTimer)
    hide()
  }
}
