export type StaffGrant = { role: string; store_id: string }
export function staffPermissions(grants: StaffGrant[]) {
  return { staff: grants.some(g => !!g.store_id), admin: grants.some(g => !!g.store_id && g.role === 'ADMIN') }
}
export function staffDestination(user: boolean, ready: boolean, allowed: boolean, path: string) {
  if (!ready) return null
  if (!user) return '/login?returnTo=' + encodeURIComponent(path)
  return allowed ? null : '/'
}
export async function switchStaff(confirm: () => boolean, logout: () => Promise<void>, navigate: (path: string) => void, path: string) {
  if (!confirm()) return
  await logout()
  navigate('/login?returnTo=' + encodeURIComponent(path))
}
