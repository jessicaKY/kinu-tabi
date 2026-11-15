import { useTranslation, displayLocale } from '../lib/i18n'
import { useEffect, useRef, useId, isValidElement, cloneElement, type ReactElement, type ButtonHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'
import { Link, type LinkProps } from 'react-router-dom'
import { ArrowRight, LoaderCircle, X } from 'lucide-react'
import { apiConfigured } from '../lib/api'
import { useBackend } from '../lib/hooks'

export const inputClass = 'w-full rounded-sm border border-line bg-paper px-4 py-3 text-sm outline-offset-2 focus:border-forest disabled:opacity-50'
export const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-3 rounded-none border border-ink px-6 py-3 text-sm transition-colors hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-45'
export const primaryClass = `${buttonClass} border-forest bg-forest text-white hover:bg-ink`
export function Button({ variant = 'secondary', className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' }) {
  const t = useTranslation()
 return <button className={`${variant === 'primary' ? primaryClass : buttonClass} ${className}`} {...props} /> }
export function ButtonLink({ primary = false, className = '', children, ...props }: LinkProps & { primary?: boolean }) {
  const t = useTranslation()
 return <Link className={`${primary ? primaryClass : buttonClass} ${className}`} {...props}>{t(children)}<ArrowRight size={15} /></Link> }
export function Eyebrow({ children }: { children: ReactNode }) {
  const t = useTranslation()
 return <p className="text-[10px] font-medium tracking-[.22em] text-forest uppercase">{t(children)}</p> }
export function PageHeading({ eyebrow, title, description }: { eyebrow: string; title: string; description?: string }) {
  const t = useTranslation()
 return <header className="mb-10 border-b border-line pb-8 md:mb-14"><Eyebrow>{t(eyebrow)}</Eyebrow><h1 className="mt-4 font-serif text-3xl leading-relaxed md:text-5xl">{t(title)}</h1>{t(description && <p className="mt-5 max-w-2xl text-sm leading-8 text-muted">{t(description)}</p>)}</header> }
export function Container({ children, className = '' }: { children: ReactNode; className?: string }) {
  const t = useTranslation()
 return <div className={`mx-auto w-full max-w-6xl px-5 py-12 md:px-10 md:py-18 ${className}`}>{t(children)}</div> }
export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
  const t = useTranslation()
 return <section className={`border border-line bg-white/20 p-5 md:p-7 ${className}`}>{t(children)}</section> }
export function Notice({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'error' | 'success' }) {
  const t = useTranslation()
 return <div role={tone === 'error' ? 'alert' : 'status'} className={`my-4 border-l-2 px-4 py-3 text-sm leading-7 ${tone === 'error' ? 'border-vermilion bg-vermilion/6 text-vermilion' : tone === 'success' ? 'border-forest bg-forest/8' : 'border-line bg-wash/65 text-muted'}`}>{t(children)}</div> }
export function ServiceNotice() {
  const t = useTranslation()
 const backend=useBackend();return !apiConfigured ? <Notice>{t("目前為前端檢查模式。商品及價格為示例；後端尚未連接，未啟用正式 AI、庫存、付款或核銷。")}</Notice> : !backend.capabilities.booking ? <Notice>{t(backend.connected?'已連接教學示範資料；登入並驗證信箱後可取得正式報價與暫留資源。付款及 AI 尚未啟用。':'正在確認後端服務；尚未開放正式預約、付款與 AI。')}</Notice> : null }
export function Loading() {
  const t = useTranslation()
 return <div role="status" className="flex items-center gap-3 py-12 text-sm text-muted"><LoaderCircle className="animate-spin motion-reduce:animate-none" size={18} />{t("載入中…")}</div> }
export function Empty({ children }: { children: ReactNode }) {
  const t = useTranslation()
 return <div className="border border-dashed border-line px-5 py-14 text-center text-sm leading-8 text-muted">{t(children)}</div> }
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  const t = useTranslation()
 const id=useId(); return <div className="block"><label htmlFor={id} className="mb-2 block text-sm">{t(label)}</label>{t(isValidElement(children)?cloneElement(children as ReactElement<{id?:string;lang?:string}>,{id,lang:displayLocale()}):children)}{t(hint && <p className="mt-2 text-xs leading-6 text-muted">{t(hint)}</p>)}</div> }
export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  const t = useTranslation()
 return <select {...props} className={`${inputClass.replace('rounded-sm', 'rounded-none')} kinu-select ${props.className ?? ''}`} /> }
export function Check({ children, ...props }: { children: ReactNode } & ButtonHTMLAttributes<HTMLInputElement> & { checked?: boolean; onChange?: React.ChangeEventHandler<HTMLInputElement> }) {
  const t = useTranslation()
 return <label className="flex min-h-11 items-start gap-3 text-sm leading-7"><input type="checkbox" className="mt-1.5 size-4 shrink-0 accent-forest" {...props} /><span>{t(children)}</span></label> }

export function Modal({ title, open, onClose, children, preventScrollOnClose = false }: { title: string; open: boolean; onClose: () => void; children: ReactNode; preventScrollOnClose?: boolean }) {
  const t = useTranslation()

  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    const dialog = ref.current
    dialog?.showModal()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { dialog?.close(); document.body.style.overflow = previousOverflow; previous?.focus({preventScroll:preventScrollOnClose}) }
  }, [open, preventScrollOnClose])
  return <dialog ref={ref} aria-label={t(title)} onCancel={onClose} onClick={event => { if (event.target === ref.current) { const rect = ref.current!.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose() } }} className="fixed inset-0 m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto border border-line bg-paper p-6 text-ink backdrop:bg-ink/60 md:p-9"><div className="mb-6 flex items-start justify-between gap-4"><h2 className="font-serif text-2xl">{t(title)}</h2><button onClick={onClose} aria-label={t("關閉對話框")} className="-mt-2 -mr-2 flex size-11 shrink-0 items-center justify-center"><X size={20} /></button></div>{t(open && children)}</dialog>
}
