import type { TransactionSummary } from '../components/BookingTransactions'
import { bookingStatus } from './bookingStates'
import { formatBookingTime } from './bookingTime'
import { paymentDisplayLabel } from './refundPresentation'

export type AdminOrderRow = TransactionSummary & {
  id?: string; bookingId?: string; bookingNo?: string; orderNo?: string
  bookingStatus?: string; storeId?: string; storeName?: string; date?: string; startTime?: string
  contact?: { name?: string; email?: string; phone?: string }
  guests?: { role: string; kimonoName: string; beltName?: string }[]
  participants?: { role: string; kimonoName: string; beltName?: string }[]
  fulfillmentStatus?: string; outstandingInventoryIds?: string[]; serviceEndReason?: string
  inventoryIds?: string[]; rentalId?: string
  audits?: { actorUid: string; action: string; createdAt: string; details?: { reason?: string } }[]
}

const bookingStates = new Set(['CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','COMPLETED','CANCELLED','NO_SHOW','PAYMENT_PENDING','SERVICE_ENDED','ATTENDED_UNFINISHED','AWAITING_HANDOVER','HANDOVER_REVIEW','OVERDUE','PARTIALLY_RETURNED'])
export function adminBookingLabel(row: AdminOrderRow) {
  if (!row.bookingNo && !row.bookingId) return '尚未成立預約'
  const status = row.bookingStatus ?? row.status
  if (!row.displayStatus && !bookingStates.has(status ?? '')) return '預約狀態待查核'
  return bookingStatus(status, row)
}

export function adminVisit(row: AdminOrderRow) {
  if (row.startTime?.includes('T')) return formatBookingTime(row.startTime, '')
  return [row.date, row.startTime].filter(Boolean).join('　')
}

export function adminOrderGuidance(row: AdminOrderRow) {
  const payment = paymentDisplayLabel(row.paymentStatus, row)
  if (row.refunds?.some(r => r.status === 'FAILED')) return '款項處理失敗，請查核退款紀錄；請勿重複操作。'
  if (row.refunds?.some(r => r.status !== 'SUCCEEDED')) return '款項仍在處理或查核中，請先確認結果，避免重複操作。'
  if (!row.bookingNo && !row.bookingId) return ['PAID','AUTHORIZED','REFUND_REQUIRED'].includes(row.paymentStatus ?? '')
    ? '付款已有紀錄，但預約尚未成立；請查核分配結果與款項處理紀錄。'
    : '預約尚未成立，請先確認付款結果。'
  if (row.fulfillmentStatus === 'OVERDUE' || row.fulfillmentStatus === 'PARTIALLY_RETURNED') return '仍有商品未歸還，請核對出借紀錄並聯絡客人。'
  if (row.fulfillmentStatus === 'HANDOVER_REVIEW') return '已跨日但交付紀錄未完成，請核對實際交付情形。'
  const status = adminBookingLabel(row)
  if (status === '已逾期') return '服務期限已過，請核對報到、出借與款項紀錄。'
  if (status.includes('未完成服務')) return '客人已到場，請核對實際服務與交付紀錄。'
  if (status === '已取消') return '預約已取消；退款或取消授權的處理結果請見款項紀錄。'
  if (payment.includes('確認中') || payment.includes('失敗')) return '請查核付款結果，再依預約與票券狀態處理。'
  if (row.fulfillmentStatus === 'RETURNED') return '商品已歸還，請依實際狀況完成檢查與整備。'
  if (row.fulfillmentStatus === 'COMPLETED' || row.fulfillmentStatus === 'SERVICE_ENDED') return ''
  if (row.fulfillmentStatus === 'RENTED') return '商品借出中；歸還時請逐件核對。'
  if (status === '已報到' || status === '待出借') return '請依實際到場與交付情形接續核銷、出借作業。'
  if (status === '預約成立') return '預約已成立，請依預約時間準備接待。'
  return '請依服務紀錄確認後續處理。'
}

export function adminNotificationLabel(rows: TransactionSummary['notifications']) {
  if (!rows) return '通知紀錄待查核'
  if (!rows?.length) return '尚無通知紀錄'
  if (rows.every(n => n.status === 'SENT')) return '已寄出'
  if (rows.some(n => n.status === 'REVIEW_REQUIRED')) return '寄送結果待查核'
  return '尚未寄出／等待寄信服務設定'
}
