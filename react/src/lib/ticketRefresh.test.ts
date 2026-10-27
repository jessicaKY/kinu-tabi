import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { startTicketRefresh } from './ticketRefresh'

const ticket = (bucket: number) => ({
  qrPayload: `ticket-${bucket}`, qrExpiresAt: new Date((bucket + 1) * 300000).toISOString(),
})
const deferred = <T>() => {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}
function setup() {
  const options = {
    fetchTicket: vi.fn(async () => ticket(Math.floor(Date.now() / 300000))),
    renderQr: vi.fn(async (payload: string) => `image:${payload}`),
    show: vi.fn(), hide: vi.fn(), onError: vi.fn(),
  }
  return options
}
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(0) })
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers() })

describe('ticket background refresh', () => {
  it('keeps the current QR visible during a slow poll and reuses unchanged content', async () => {
    const o = setup(); const stop = startTicketRefresh(o)
    await vi.advanceTimersByTimeAsync(0)
    const pending = deferred<ReturnType<typeof ticket>>()
    o.fetchTicket.mockReturnValueOnce(pending.promise)
    await vi.advanceTimersByTimeAsync(30000)
    expect(o.hide).not.toHaveBeenCalled()
    expect(o.show).toHaveBeenLastCalledWith(ticket(0), 'image:ticket-0')
    pending.resolve(ticket(0)); await vi.advanceTimersByTimeAsync(0)
    expect(o.renderQr).toHaveBeenCalledTimes(1)
    expect(o.hide).not.toHaveBeenCalled()
    stop()
  })
  it('continues the five-minute rotation and never extends the first ticket expiry', async () => {
    const o = setup(); const stop = startTicketRefresh(o)
    await vi.advanceTimersByTimeAsync(299999)
    expect(o.renderQr).toHaveBeenCalledTimes(1)
    expect(o.hide).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(o.renderQr).toHaveBeenLastCalledWith('ticket-1')
    expect(o.show).toHaveBeenLastCalledWith(ticket(1), 'image:ticket-1')
    stop()
  })
  it('hides an expired QR even when a network request has not finished', async () => {
    const o = setup(); const stop = startTicketRefresh(o)
    await vi.advanceTimersByTimeAsync(0)
    const pending = deferred<ReturnType<typeof ticket>>()
    o.fetchTicket.mockReturnValueOnce(pending.promise)
    await vi.advanceTimersByTimeAsync(300000)
    expect(o.hide).toHaveBeenCalledTimes(1)
    pending.resolve(ticket(1)); await vi.advanceTimersByTimeAsync(0)
    expect(o.show).toHaveBeenLastCalledWith(ticket(1), 'image:ticket-1')
    stop()
  })
  it('does not display an image that expires while QR generation is pending', async () => {
    const o = setup(); const pending = deferred<string>()
    o.renderQr.mockReturnValueOnce(pending.promise)
    const stop = startTicketRefresh(o)
    await vi.advanceTimersByTimeAsync(300000)
    pending.resolve('expired-image'); await vi.advanceTimersByTimeAsync(0)
    expect(o.show).not.toHaveBeenCalled()
    expect(o.hide).toHaveBeenCalled()
    stop()
  })
  it('hides a rejected or invalid ticket rather than keeping it on screen', async () => {
    const o = setup(); const stop = startTicketRefresh(o)
    await vi.advanceTimersByTimeAsync(0)
    o.fetchTicket.mockRejectedValueOnce(new Error('No longer eligible'))
    await vi.advanceTimersByTimeAsync(30000)
    expect(o.hide).toHaveBeenCalledTimes(1)
    expect(o.onError).toHaveBeenCalledOnce()
    stop()
  })
  it('ignores late completion when the modal closes or the booking changes', async () => {
    const o = setup(); const pending = deferred<ReturnType<typeof ticket>>()
    o.fetchTicket.mockReturnValueOnce(pending.promise)
    const stop = startTicketRefresh(o); stop()
    pending.resolve(ticket(0)); await vi.advanceTimersByTimeAsync(300000)
    expect(o.show).not.toHaveBeenCalled()
    expect(o.renderQr).not.toHaveBeenCalled()
    expect(o.fetchTicket).toHaveBeenCalledOnce()
  })
  it('does not render a malformed expiry', async () => {
    const o = setup()
    o.fetchTicket.mockResolvedValue({ qrPayload: 'invalid', qrExpiresAt: 'invalid' })
    const stop = startTicketRefresh(o); await vi.advanceTimersByTimeAsync(0)
    expect(o.show).not.toHaveBeenCalled()
    expect(o.renderQr).not.toHaveBeenCalled()
    expect(o.hide).toHaveBeenCalledOnce()
    stop()
  })
})
