import { useTranslation } from '../lib/i18n'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { buttonClass } from './ui'

export function BookingReturn({ to }: { to: string | null }) {
  const t = useTranslation()

  return to ? <Link to={to} className={buttonClass}><ArrowLeft size={14}/>{t("返回預約")}</Link> : null
}
