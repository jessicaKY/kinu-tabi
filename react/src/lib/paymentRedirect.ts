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
