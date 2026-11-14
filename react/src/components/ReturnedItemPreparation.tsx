import { needsReturnedPreparation, type PreparationUnit as Unit } from '../lib/returnedPreparation'
import { useEffect, useState } from 'react'
import { useAuth } from '../lib/auth'
import { actionKey, request, unwrap } from '../lib/api'
import { useTranslation } from '../lib/i18n'
import { Button, Field, Loading, Modal, Notice, Select, inputClass } from './ui'

const statusLabels: Record<string, string> = { AVAILABLE: '可用', CLEANING: '清潔中', MAINTENANCE: '維修中', RENTED: '出借中', INACTIVE: '停用／遺失' }

export function ReturnedItemPreparation({ inventoryIds, rentalId, onClose, onUpdated }: {
  inventoryIds: string[]; rentalId: string; onClose: () => void; onUpdated: () => void
}) {
  const needsPreparation = (unit: Unit) => needsReturnedPreparation(unit, rentalId)
  const t = useTranslation()
  const auth = useAuth()
  const [units, setUnits] = useState<Unit[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [reason, setReason] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [reload, setReload] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true); setError(''); setUnits([]); setSelectedId(''); setReason('')
    auth.token().then(async token => {
      const items = await Promise.all([...new Set(inventoryIds)].map(async id => {
        const item = unwrap(await request<Unit | { data: Unit }>('/api/admin/inventory/' + encodeURIComponent(id), { token, signal: controller.signal }))
        if (item.inventoryId !== id) throw new Error(t('商品資料不符，請重新載入。'))
        return item
      }))
      if (!controller.signal.aborted) {
        setUnits(items); setSelectedId((items.find(needsPreparation) ?? items[0])?.inventoryId ?? '')
      }
    }).catch(error => { if (!controller.signal.aborted) setError((error as Error).message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [inventoryIds, rentalId, auth.user?.uid, reload])

  const selected = units.find(unit => unit.inventoryId === selectedId)
  const remaining = units.filter(needsPreparation)
  const allAvailable = units.length > 0 && units.every(unit => unit.status === 'AVAILABLE')
  async function save() {
    if (!selected || !needsPreparation(selected) || busy) return
    setBusy(true); setError(''); setMessage('')
    try {
      const token = await auth.token()
      const fresh = unwrap(await request<Unit | { data: Unit }>('/api/admin/inventory/' + encodeURIComponent(selected.inventoryId), { token }))
      if (fresh.inventoryId !== selected.inventoryId || !needsPreparation(fresh)) {
        setReload(value => value + 1)
        setMessage(t('商品狀態已變更，已重新載入，請核對後再處理。'))
        return
      }
      await request('/api/admin/inventory/' + encodeURIComponent(selected.inventoryId), {
        method: 'PATCH', token, key: actionKey(), body: { status: 'AVAILABLE', reason: reason.trim() || '門市整備：可用' },
      })
      const updated = units.map(unit => unit.inventoryId === selected.inventoryId ? { ...unit, status: 'AVAILABLE' } : unit)
      setUnits(updated); setSelectedId((updated.find(needsPreparation) ?? updated.find(unit => unit.inventoryId === selected.inventoryId))!.inventoryId)
      setReason(''); setMessage(t(selected.name) + '：' + t('已完成整備，恢復可用。')); onUpdated()
    } catch (error) { setError((error as Error).message) }
    finally { setBusy(false) }
  }
  return <Modal title={t('此預約已歸還商品整備')} open onClose={() => { if (!busy) onClose() }}>
    <div className="space-y-5" onKeyDownCapture={event => { if (busy && event.key === 'Escape') event.preventDefault() }}>
      <p className="text-sm text-muted">{t('僅帶入此預約已歸還且尚待整備的商品。完成實際檢查、清潔或維修後，再逐件確認恢復可用。')}</p>
      {loading ? <Loading/> : units.length > 0 ? <>
        <Field label={t('本次歸還商品')}><Select value={selectedId} disabled={busy} onChange={event => { setSelectedId(event.target.value); setReason(''); setError(''); setMessage('') }}>
          {units.map(unit => <option key={unit.inventoryId} value={unit.inventoryId}>{t(unit.name)} · {t('單件')} {unit.inventoryId.split('-').at(-1)} · {t(statusLabels[unit.status] ?? unit.status)}</option>)}
        </Select></Field>
        {selected && <div className="flex gap-4">{selected.imageUrl && <img src={selected.imageUrl} alt={t(selected.name)} className="h-32 w-24 object-contain"/>}<div><p>{t(selected.name)}</p><p className="mt-2 text-sm">{t(selected.storeName ?? '')}</p><p className="mt-2 text-sm">{t('目前狀態：')}{t(statusLabels[selected.status] ?? selected.status)}</p></div></div>}
        <p role="status" className="text-sm">{allAvailable ? t('本次歸還商品已全數恢復可用。') : t('尚有 {count} 件待整備。').replace('{count}', String(remaining.length))}</p>
        {selected && needsPreparation(selected) ? <form className="space-y-5" onSubmit={event => { event.preventDefault(); void save() }}>
          <Field label={t('備註（選填）')}><input className={inputClass} value={reason} maxLength={500} disabled={busy} onChange={event => setReason(event.target.value)}/></Field>
          <Button variant="primary" type="submit" disabled={busy}>{t(busy ? '處理中…' : '整備完成，恢復可用')}</Button>
        </form> : selected && selected.status !== 'AVAILABLE' ? <Notice>{t('此商品已不屬於這筆租借的待整備項目，請重新核對。')}</Notice> : null}
      </> : null}
      {message && <Notice tone="success">{message}</Notice>}
      {error && <Notice tone="error">{error}<Button disabled={busy} onClick={() => setReload(value => value + 1)}>{t('重新載入商品')}</Button></Notice>}
    </div>
  </Modal>
}
