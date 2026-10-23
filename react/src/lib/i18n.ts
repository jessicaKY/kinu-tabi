import { useSyncExternalStore } from 'react'
import english from '../locales/en.json'

export type Language = 'zh' | 'en'
const storageKey = 'kinu:language'
const dictionary: Readonly<Record<string, string>> = english
const listeners = new Set<() => void>()
const isLanguage = (value: unknown): value is Language => value === 'zh' || value === 'en'
function savedLanguage(): Language {
  try { const value = localStorage.getItem(storageKey); return isLanguage(value) ? value : 'zh' } catch { return 'zh' }
}
let language: Language = savedLanguage()
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener) } }
export const currentLanguage = () => language
export const displayLocale = () => language === 'en' ? 'en-US' : 'zh-TW'
export function setLanguage(next: Language) {
  if (!isLanguage(next)) return
  language = next
  try { localStorage.setItem(storageKey, next) } catch { /* Switching still works without browser storage. */ }
  listeners.forEach(listener => listener())
}
if (typeof window !== 'undefined') window.addEventListener('storage', event => {
  if (event.key === storageKey || event.key === null) {
    language = savedLanguage()
    listeners.forEach(listener => listener())
  }
})
export function useLanguage() {
  return useSyncExternalStore(subscribe, currentLanguage, () => 'zh' as const)
}
const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// Match only catalogued templates; no user data is sent to translation services.
const templates = Object.entries(dictionary).filter(([key]) => /\{\d+\}/.test(key)).map(([key, translation]) => ({
  expression: new RegExp('^' + key.split(/\{\d+\}/).map(escapeRegExp).join(key === '{0} 人方案' ? '(\\d+)' : '(.+?)') + '$'), translation,
})).sort((a, b) => b.expression.source.length - a.expression.source.length)
export function translateText(text: string, locale: Language): string {
  if (locale === 'zh') return text
  if (Object.hasOwn(dictionary, text)) return dictionary[text]
  const normalized = text.replace(/\s+/g, ' ').trim()
  if (Object.hasOwn(dictionary, normalized)) return (text.match(/^\s*/)?.[0] ?? '') + dictionary[normalized] + (text.match(/\s*$/)?.[0] ?? '')
  for (const { expression, translation } of templates) {
    const match = expression.exec(normalized)
    if (match) return translation.replace(/\{(\d+)\}/g, (_, index: string) => translateText(match[Number(index) + 1], locale))
  }
  // Split outer summaries first, so a known phrase containing 、 remains a single dictionary entry.
  for (const separator of [/([；])/, /( · )/, /([：])/, /([／｜])/, /([、])/]) {
    if (separator.test(text)) return text.split(separator).map(part => separator.test(part) ? part : translateText(part, locale)).join('')
  }
  return text
}
export function translate<T>(value: T, locale: Language): T {
  if (typeof value === 'string') return translateText(value, locale) as T
  if (Array.isArray(value)) return value.map(item => translate(item, locale)) as T
  // Preserve elements, numbers and booleans, so the component tree and form state stay intact.
  return value
}
export const t = <T,>(value: T): T => translate(value, language)
export function useTranslation() {
  const locale = useLanguage()
  return <T,>(value: T): T => translate(value, locale)
}

export const matchesTranslatedText = (text: string, query: string) => text.includes(query) || translateText(text, 'en').toLocaleLowerCase('en-US').includes(query.toLocaleLowerCase('en-US'))
