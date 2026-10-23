import { useTranslation } from '../lib/i18n'
import { Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { canUseMemberFeatures } from '../lib/memberAccess'
import { Button, ButtonLink, Container, Loading, Notice, PageHeading } from './ui'

export function VerifiedMemberGate() {
  const t = useTranslation()

  const auth = useAuth()
  const location = useLocation()
  if (!auth.ready) return <Container><Loading /></Container>
  if (canUseMemberFeatures(auth.user)) return <Outlet />
  const returnTo = encodeURIComponent(location.pathname + location.search)
  return <Container><PageHeading eyebrow="MEMBER ACCESS" title={t(auth.user ? '請先完成信箱驗證' : '請先登入會員')} />
    <Notice>{t("所有會員功能均須註冊、登入並完成電子信箱驗證，包含收藏、AI 試穿、生成圖、預約管理與 AI 小幫手。")}</Notice>
    <div className="flex flex-wrap gap-3"><ButtonLink primary to={(auth.user ? '/verify-email' : '/login') + '?returnTo=' + returnTo}>{t(auth.user ? '前往驗證信箱' : '會員登入')}</ButtonLink>
      {t(auth.user && <Button onClick={() => void auth.logout()}>{t("登出")}</Button>)}</div>
  </Container>
}
