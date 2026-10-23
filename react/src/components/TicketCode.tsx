import { displayLocale, useTranslation } from '../lib/i18n'

export function TicketCode({code,expiresAt}:{code?:string;expiresAt?:string}) {
  const t=useTranslation()
  const expiry=expiresAt?new Date(expiresAt).getTime():NaN
  if(!code||!/^[0-9]{6}$/.test(code)||!Number.isFinite(expiry)||expiry<=Date.now()) return null
  return <div className="mt-4 text-center" role="status" aria-live="polite"><p className="text-sm">{t('6 位數核銷碼（免掃碼）')}</p><p className="mt-2 font-serif text-2xl" aria-label={t('6 位數核銷碼')}>{code}</p><p className="mt-3 text-xs">{t('有效至：')}{new Date(expiresAt).toLocaleTimeString(displayLocale(),{timeZone:'Asia/Tokyo'})}{t('（日本時間）')}</p><p className="mt-3 text-xs leading-7 text-muted">{t('QR Code 或核銷碼擇一使用，每 5 分鐘更新，僅可核銷一次。')}</p></div>
}
