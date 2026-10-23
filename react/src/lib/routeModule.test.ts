import { describe, expect, it, vi } from 'vitest'
import { loadRouteModule } from './routeModule'

function environment() {
  const values = new Map<string, string>()
  return {
    storage: { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value) } },
    location: { pathname: '/booking', search: '?plan=plan-couple&femaleKimono=F1&maleKimono=M1', reload: vi.fn() },
    now: () => 100_000,
  }
}

describe('booking module recovery', () => {
  it('leaves a successful first visit untouched', async () => {
    const env = environment(); const module = { Booking: 'ready' }
    expect(await loadRouteModule(async () => module, env)).toBe(module)
    expect(env.location.reload).not.toHaveBeenCalled()
  })
  it.each(['Failed to fetch dynamically imported module: /assets/Booking-old.js', 'Importing a module script failed.', 'error loading dynamically imported module'])('recovers a missing chunk once at the same URL: %s', async message => {
    const env = environment(); const error = new TypeError(message)
    let rejected = false
    void loadRouteModule(async () => { throw error }, env).catch(() => { rejected = true })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(env.location.reload).toHaveBeenCalledTimes(1)
    expect(env.location.search).toBe('?plan=plan-couple&femaleKimono=F1&maleKimono=M1')
    expect(rejected).toBe(false)
    await expect(loadRouteModule(async () => { throw error }, env)).rejects.toBe(error)
    expect(env.location.reload).toHaveBeenCalledTimes(1)
  })
  it('does not hide application exceptions or retry booking/payment requests', async () => {
    const env = environment(); const error = new Error('Cannot read properties of undefined')
    await expect(loadRouteModule(async () => { throw error }, env)).rejects.toBe(error)
    expect(env.location.reload).not.toHaveBeenCalled()
  })
  it('does not loop when browser storage is blocked', async () => {
    const env = environment(); env.storage.setItem = () => { throw new Error('blocked') }
    const error = new TypeError('Failed to fetch dynamically imported module')
    await expect(loadRouteModule(async () => { throw error }, env)).rejects.toBe(error)
    expect(env.location.reload).not.toHaveBeenCalled()
  })
  it('allows recovery after the cooldown', async () => {
    const env = environment()
    env.storage.setItem('kinu:route-module-reload:' + env.location.pathname + env.location.search, '1')
    void loadRouteModule(async () => { throw new TypeError('Failed to fetch dynamically imported module') }, env)
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(env.location.reload).toHaveBeenCalledTimes(1)
  })
})
