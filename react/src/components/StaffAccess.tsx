import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { ApiError, request, unwrap } from '../lib/api'
import { staffDestination, staffPermissions, type StaffGrant } from '../lib/staffAccess'
import { Container, Loading, Notice } from './ui'
import { useTranslation } from '../lib/i18n'

const denied = { staff: false, admin: false }
const Context = createContext({ ...denied, ready: false, error: '' })
export const useStaffAccess = () => useContext(Context)
export function StaffAccessProvider({ children }: { children: ReactNode }) {
  const auth = useAuth()
  const key = `${auth.user?.uid ?? ''}:${auth.sessionVersion}`
  const [result, setResult] = useState({ key: '', ...denied, error: '' })
  useEffect(() => {
    if (!auth.ready || !auth.user?.emailVerified) return
    const controller = new AbortController()
    const current = auth.user
    void (async () => {
      try {
        await request('/api/health', { signal: controller.signal })
        const value = unwrap(await request<{ data: { grants: StaffGrant[] } }>('/api/admin/me', { token: await current.getIdToken(), signal: controller.signal }))
        if (!controller.signal.aborted) setResult({ key, ...staffPermissions(value.grants), error: '' })
      } catch (error) {
        if (!controller.signal.aborted) setResult({ key, ...denied, error: error instanceof ApiError && [401,403].includes(error.status) ? '' : (error as Error).message })
      }
    })()
    return () => controller.abort()
  }, [key, auth.ready, auth.user?.emailVerified])
  const access = !auth.user?.emailVerified ? { ...denied, ready: auth.ready, error: '' } : result.key === key ? { ...result, ready: true } : { ...denied, ready: false, error: '' }
  return <Context.Provider value={access}>{children}</Context.Provider>
}
export function StaffGate({ admin = false }: { admin?: boolean }) {
  const auth = useAuth(), access = useStaffAccess(), location = useLocation(), t = useTranslation()
  if (!auth.ready || !access.ready) return <Container><Loading /></Container>
  if (access.error) return <Container><Notice>{t(access.error)}</Notice></Container>
  const target = staffDestination(!!auth.user, access.ready, admin ? access.admin : access.staff, location.pathname + location.search)
  return target ? <Navigate to={target} replace /> : <Outlet />
}
