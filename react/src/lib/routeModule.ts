type Recovery = {
  storage: Pick<Storage, 'getItem' | 'setItem'>
  location: Pick<Location, 'pathname' | 'search' | 'reload'>
  now: () => number
  build?: string
}

// An open tab may still reference a chunk removed by a newer deployment.
// Reload the same URL once, before React permanently caches the rejected import.
export async function loadRouteModule<T>(load: () => Promise<T>, recovery?: Recovery): Promise<T> {
  try { return await load() } catch (error) {
    const message = error instanceof Error ? error.message : ''
    if (!/Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS/i.test(message)) throw error
    try {
      const { storage, location, now } = recovery ?? { storage: window.sessionStorage, location: window.location, now: Date.now }
      const key = 'kinu:route-module-reload:' + (recovery?.build ?? import.meta.url) + ':' + location.pathname + location.search
      const previous = storage.getItem(key)
      const time = now()
      if (previous !== null && Number.isFinite(Number(previous)) && time - Number(previous) < 60_000) throw error
      storage.setItem(key, String(time))
      location.reload()
    } catch { throw error }
    // Keep Suspense visible while the browser replaces the outdated document.
    return await new Promise<T>(() => {})
  }
}
