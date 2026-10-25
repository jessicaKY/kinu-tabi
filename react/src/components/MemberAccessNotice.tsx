import type { MouseEventHandler } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { useTranslation } from '../lib/i18n'

export function MemberAccessNotice({ feature, returnTo, onNavigate }: { feature: string; returnTo?: string; onNavigate?: MouseEventHandler<HTMLAnchorElement> }) {
  const auth = useAuth()
  const location = useLocation()
  const t = useTranslation()
  if (auth.user?.emailVerified) return null
  const target = returnTo ?? location.pathname + location.search
  return <p className="mt-3 text-xs leading-7 text-muted">
    {t(feature)}{t(auth.user ? '，請先完成 Email 驗證。' : '，必須登入會員並完成 Email 驗證。')}{' '}
    <Link className="text-forest underline underline-offset-4" onClick={onNavigate}
      to={(auth.user ? '/verify-email' : '/login') + '?returnTo=' + encodeURIComponent(target)}>
      {t(auth.user ? '前往驗證 Email' : '登入／註冊')}
    </Link>
  </p>
}
