import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { inputClass } from './ui'
import { inventoryMonthDays, shiftInventoryMonth } from '../lib/inventoryCalendar'

export function InventoryCalendar({ id, value, onChange, label = '查詢日期（日本時間）', allowClear = false, min, max, required = false, focusMonthOnChange = false }: { id?: string; value: string; onChange: (day: string) => void; label?: string; allowClear?: boolean; min?: string; max?: string; required?: boolean; focusMonthOnChange?: boolean }) {
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tokyo' }).format(new Date())
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState(value.slice(0, 7) || today.slice(0, 7))
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const calendar = useRef<HTMLDivElement>(null)
  const monthHeading = useRef<HTMLParagraphElement>(null)
  const focusUpdatedMonth = useRef(false)
  const dialogId = useId()
  const [year, number] = month.split('-')

  useEffect(() => {
    if (!open) return
    calendar.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus()
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  useLayoutEffect(() => {
    if (!focusUpdatedMonth.current) return
    focusUpdatedMonth.current = false
    monthHeading.current?.focus()
  }, [month])

  function changeMonth(offset: number) {
    focusUpdatedMonth.current = focusMonthOnChange
    setMonth(shiftInventoryMonth(month, offset))
  }

  function close() { setOpen(false); trigger.current?.focus() }

  return <div ref={root} className="relative" onKeyDown={event => {
    if (open && event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
  }} onBlur={event => {
    if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget as Node)) setOpen(false)
  }}>
    {(required || min || max) && <input type="date" className="sr-only" tabIndex={-1} aria-hidden="true"
      value={value} min={min} max={max} required={required} onChange={event => onChange(event.target.value)}
      onInvalid={event => { event.preventDefault(); setOpen(true); trigger.current?.focus() }} />}
    <button id={id} ref={trigger} type="button" className={inputClass}
      aria-label={`${label}：${value || '未選擇'}`} aria-haspopup="dialog" aria-expanded={open}
      aria-controls={open ? dialogId : undefined}
      onClick={() => { if (!open) setMonth(value.slice(0, 7) || today.slice(0, 7)); setOpen(!open) }}>
      <span className="flex items-center justify-between gap-3"><span>{value || '選擇日期'}</span><CalendarDays size={18} className="text-forest" aria-hidden="true" /></span>
    </button>
    {open && <div ref={calendar} id={dialogId} role="dialog" aria-label={`選擇${label}`}
      className="absolute right-0 top-full z-30 mt-2 w-full max-w-sm rounded-sm border border-line bg-paper p-3 text-ink shadow-sm sm:p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <button type="button" aria-label="上個月" disabled={month === '0100-01'} onClick={() => changeMonth(-1)} className="flex size-10 items-center justify-center rounded-sm text-forest hover:bg-wash focus-visible:outline-forest disabled:opacity-50"><ChevronLeft size={18} aria-hidden="true" /></button>
        <p ref={monthHeading} role={focusMonthOnChange ? 'heading' : undefined}
          aria-level={focusMonthOnChange ? 3 : undefined}
          tabIndex={focusMonthOnChange ? -1 : undefined}
          aria-live={focusMonthOnChange ? undefined : 'polite'} className="font-serif text-lg">{`${year} 年 ${Number(number)} 月`}</p>
        <button type="button" aria-label="下個月" disabled={month === '9999-12'} onClick={() => changeMonth(1)} className="flex size-10 items-center justify-center rounded-sm text-forest hover:bg-wash focus-visible:outline-forest disabled:opacity-50"><ChevronRight size={18} aria-hidden="true" /></button>
      </div>
      <div className="grid grid-cols-7 text-center text-sm">
        {['日', '一', '二', '三', '四', '五', '六'].map(label => <span key={label} className="pb-2 text-xs text-muted">{label}</span>)}
        {inventoryMonthDays(month).map((day, index) => day ? <button key={day} type="button"
          disabled={Boolean((min && day < min) || (max && day > max))}
          aria-label={day} aria-pressed={day === value} aria-current={day === today ? 'date' : undefined}
          className={`min-h-10 rounded-sm border text-sm outline-offset-2 focus-visible:outline-forest ${(min && day < min) || (max && day > max) ? 'cursor-not-allowed opacity-30 ' : ''}${day === value ? 'border-forest bg-forest text-paper' : day === today ? 'border-forest text-forest hover:bg-wash' : 'border-transparent hover:bg-wash'}`}
          onClick={() => { onChange(day); close() }}>{Number(day.slice(-2))}</button> : <span key={`blank-${index}`} aria-hidden="true" />)}
      </div>
      {allowClear && value && <button type="button" className="mt-3 w-full border-t border-line pt-3 text-sm text-forest underline" onClick={() => { onChange(''); close() }}>清除日期篩選</button>}
    </div>}
  </div>
}
