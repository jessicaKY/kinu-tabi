import '../admin-mobile.css'
import type { ReactNode } from 'react'
import { CircleCheck, ClipboardList } from 'lucide-react'
import { useTranslation, displayLocale } from '../lib/i18n'
import { money, paymentLabel } from '../lib/domain'
import { refundPresentation, financeSummaryItems } from '../lib/refundPresentation'
import { bookingStatus } from '../lib/bookingStates'
import { adminBookingLabel, adminVisit, adminOrderGuidance, adminNotificationLabel, type AdminOrderRow } from '../lib/adminOrderPresentation'
import { Panel } from './ui'

export function AdminOrderCard({ row, actions, detail = false, mobileActions = false }: { row: AdminOrderRow; actions: ReactNode; detail?: boolean; mobileActions?: boolean }) {
  const t = useTranslation()
  const guests = row.participants ?? row.guests ?? []
  const name = row.contact?.name?.trim()
  const count = guests.length ? `${guests.length} ${t('位旅客')}` : ''
  const heading = [name, count].filter(Boolean).join('｜') || t('姓名未提供')
  const payment = paymentLabel(row.paymentStatus, row) || t('款項狀態待查核')
  const guidance = adminOrderGuidance(row)
  const store = row.storeName ?? ({ 'store-tokyo-asakusa': '東京・淺草店', 'store-kyoto-gion': '京都・祇園店' }[row.storeId ?? ''] ?? row.storeId)
  const financeItems = financeSummaryItems(row)
  return <Panel>
    <div className={`flex flex-wrap items-start justify-between gap-4${mobileActions ? ' admin-mobile-order-header' : ''}`}>
      <div className="admin-order-identity min-w-0 flex-1 break-words">
        <h3 className="font-serif text-2xl">{heading}</h3>
        <p className="mt-1 break-all text-xs text-muted">{t(row.bookingNo ? '預約編號：' : '交易編號：')}{row.bookingNo ?? row.orderNo ?? row.id}</p>
      </div>
      <div className="admin-order-actions flex shrink-0 flex-wrap justify-end gap-2 empty:hidden">{actions}</div>
    </div>
    <div className="mt-5 flex flex-wrap items-baseline gap-x-5 gap-y-1">
      <p className="text-lg font-medium">{adminVisit(row) || t('預約時間未提供')} <span className="text-xs font-normal text-muted">{t('日本時間')}</span></p>
      {store && <p className="text-sm">{t(store)}</p>}
    </div>
    <div className="mt-6 grid grid-cols-2 divide-x divide-line border border-line">
      <div className="p-3 sm:p-4"><p className="text-xs text-muted">{t('預約狀態')}</p><p className="mt-2 text-base font-medium">{t(adminBookingLabel(row))}</p></div>
      <div className="p-3 sm:p-4"><p className="text-xs text-muted">{t('付款狀態：')}</p><p className="mt-2 flex items-start gap-2 text-base font-medium text-forest">{row.paymentStatus === 'PAID' && !row.refunds?.length ? <CircleCheck className="mt-1 shrink-0" size={16} aria-hidden="true"/> : null}{t(payment)}</p></div>
    </div>
    {guidance && <div className="mt-4 flex items-start gap-3 bg-wash p-4"><ClipboardList size={18} className="mt-1 shrink-0 text-forest" aria-hidden="true"/><div><p className="text-sm font-medium">{t('處理提示')}</p><p className="mt-1 text-sm leading-7">{t(guidance)}</p></div></div>}
    {row.fulfillmentStatus && <p className="mt-4 text-sm">{t('租借進度：')}{t(({ RENTED:'借出中', RETURNED:'已歸還・請核對整備', COMPLETED:'已完成' } as Record<string,string>)[row.fulfillmentStatus] ?? bookingStatus(row.fulfillmentStatus))}{row.outstandingInventoryIds?.length ? ` · ${t('尚未歸還')} ${row.outstandingInventoryIds.length} ${t('件')}` : ''}{row.serviceEndReason ? ` · ${row.serviceEndReason}` : ''}</p>}
    <div className="my-5 flex flex-wrap items-baseline justify-between gap-3"><span className="text-sm">{t('訂單總額：')}</span><span className="text-2xl font-medium">{row.total === undefined ? t('金額待查核') : money(row.total)}</span></div>
    {financeItems.length > 0 && <div className="mb-5 space-y-2 text-sm">{financeItems.map(item => <p key={item.label}>{t(item.label)}{item.amount !== undefined ? money(item.amount) : ''}</p>)}</div>}
    {guests.length > 0 && <section className="border-t border-line pt-4"><h4 className="text-sm font-medium">{t('租借搭配')} <span className="font-normal text-muted">· {t('統一尺寸')}</span></h4><div className="mt-3 space-y-3">{guests.map((guest,i) => <div key={i} className="grid grid-cols-[40px_1fr] gap-3 text-sm"><span className="text-muted">{t(guest.role === 'FEMALE' ? '女生' : '男生')}</span><div><p>{t(guest.kimonoName)}</p><p className="mt-1 text-xs text-muted">{guest.role === 'MALE' ? t('無配件') : `${t('腰帶')} · ${t(guest.beltName ?? '未加選腰帶')}`}</p></div></div>)}</div></section>}
    <details className="mt-5 border-t border-line pt-3">
      <summary className="min-h-9 text-sm text-forest">{t('交易與通知紀錄')}</summary>
      <div className="mt-3 space-y-3 text-sm leading-7">
        {row.orderNo && <p className="break-all">{t('交易編號：')}{row.orderNo}</p>}
        {row.refunds === undefined ? <p>{t('退款紀錄待查核')}</p> : row.refunds.length === 0 ? <p>{t('尚無退款或取消授權紀錄')}</p> : row.refunds.map(refund => {
          const display = refundPresentation(refund, row.finance?.capturedAmount)
          return <div key={refund.id}><p>{t(display.amountLabel)}{money(refund.amount)} · {t(display.label)}</p><p className="text-xs text-muted">{t(display.notice)}</p><p className="break-all text-xs text-muted">{t('處理編號：')}{refund.id}</p></div>
        })}
        {row.cancellations?.map((item,i) => <p key={i}>{t(item.kind === 'WEATHER' ? '攝影取消' : item.kind === 'MERCHANT' ? '商家取消' : '會員取消')}：{t(item.reason)}{item.amount === 0 && item.kind !== 'WEATHER' && ['AUTHORIZED','PAID','PARTIALLY_REFUNDED'].includes(row.paymentStatus ?? '') ? t('（依政策不退款）') : ''}</p>)}
        <p>{t('通知 Email：')}{t(adminNotificationLabel(row.notifications))}</p>
      </div>
    </details>
    {detail && <div className="mt-5 space-y-3 border-t border-line pt-4 text-sm">
      {row.contact && <p className="break-words">{t('聯絡人：')}{row.contact.name} · {row.contact.email} · {row.contact.phone}</p>}
      {(row.inventoryIds?.length ?? 0) > 0 && <p className="break-all">{t('分配庫存：')}{row.inventoryIds!.join('、')}</p>}
      {row.rentalId && <p className="break-all">{t('租借編號：')}{row.rentalId}</p>}
      {(row.audits?.length ?? 0) > 0 && <details><summary>{t('操作紀錄')}</summary>{row.audits!.map((audit,i) => <p key={i} className="mt-3 break-words text-xs leading-7">{new Date(audit.createdAt).toLocaleString(displayLocale(), { timeZone:'Asia/Tokyo' })} · {t(audit.action)} · {audit.actorUid}{audit.details?.reason ? ` · ${audit.details.reason}` : ''}</p>)}</details>}
    </div>}
  </Panel>
}
