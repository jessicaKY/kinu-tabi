import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { initializeApp } from 'firebase/app'
import { getAuth, onIdTokenChanged, EmailAuthProvider, reauthenticateWithCredential, signOut, signInWithEmailAndPassword, createUserWithEmailAndPassword, sendEmailVerification, sendPasswordResetEmail, type User } from 'firebase/auth'
import { request, backendSnapshot, subscribeBackend } from './api'
import { canUseMemberFeatures } from './memberAccess'

const config = { apiKey: import.meta.env.VITE_FIREBASE_API_KEY, authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN, projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID, appId: import.meta.env.VITE_FIREBASE_APP_ID }
export const authConfigured = Object.values(config).every(Boolean)
const auth = authConfigured ? getAuth(initializeApp(config)) : null
type AuthContextType = { user: User | null; ready: boolean; sessionVersion:number; token: () => Promise<string>; login: (email: string, password: string) => Promise<void>; register: (email: string, password: string) => Promise<void>; logout: () => Promise<void>; verify: () => Promise<void>; reset: (email: string) => Promise<void>; refresh: () => Promise<void>; reauthenticate: (password:string) => Promise<void> }
const Context = createContext<AuthContextType | null>(null)
const requireAuth = () => { if (!auth) throw new Error('尚未設定 Firebase，登入服務未啟用。'); return auth }
export function AuthProvider({ children }: { children: ReactNode }) {
  const backend=useSyncExternalStore(subscribeBackend,backendSnapshot,backendSnapshot)
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(!auth)
  const [sessionVersion, setRevision] = useState(0)
  useEffect(() => { if (!auth) return; return onIdTokenChanged(auth, current => { setUser(current); setReady(true);setRevision(v=>v+1) }) }, [])
  const value: AuthContextType = {
    user, ready, sessionVersion,
    reauthenticate: async password => { const u=requireAuth().currentUser; if(!u?.email)throw new Error('請先登入。'); await reauthenticateWithCredential(u,EmailAuthProvider.credential(u.email,password)); await u.getIdToken(true) },
    token: async () => { const u = requireAuth().currentUser; if (!u) throw new Error('請先登入。'); if (!canUseMemberFeatures(u)) throw new Error('請先完成信箱驗證，再使用會員功能。'); return u.getIdToken() },
    login: async (email, password) => { await signInWithEmailAndPassword(requireAuth(), email, password) },
    register: async (email, password) => { const result = await createUserWithEmailAndPassword(requireAuth(), email, password); await sendEmailVerification(result.user) },
    logout: async () => { await signOut(requireAuth()); for (const key of Object.keys(sessionStorage)) if (key.startsWith('kinu:')) sessionStorage.removeItem(key) },
    verify: async () => { const u = requireAuth().currentUser; if (!u) throw new Error('請先登入。'); await sendEmailVerification(u) },
    reset: async email => { await sendPasswordResetEmail(requireAuth(), email) },
    refresh: async () => { const u = requireAuth().currentUser; if (u) { await u.reload(); await u.getIdToken(true); setUser(u); setRevision(v => v + 1) } },
  }
  useEffect(() => {
    if (!user?.emailVerified||!backend.capabilities.account) return
    let active = true
    user.getIdToken().then(token => active && request('/api/account', { method: 'PUT', token })).catch(() => {})
    return () => { active = false }
  }, [user?.uid,user?.emailVerified,backend.capabilities.account])
  return <Context.Provider value={value}>{children}</Context.Provider>
}
export const useAuth = () => { const context = useContext(Context); if (!context) throw new Error('AuthProvider required'); return context }
