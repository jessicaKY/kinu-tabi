import type { Ref } from 'react'
import { Check } from './ui'
import { useTranslation } from '../lib/i18n'
import type { RentalUnit } from '../lib/rentalSelection'

export function RentalItems({ label, units, selected = [], onChange, containerRef, minHeight, disabled }: {
  containerRef?: Ref<HTMLFieldSetElement>
  minHeight?: number
  disabled?: boolean
  label: string
  units: RentalUnit[]
  selected?: string[]
  onChange?: (ids: string[]) => void
}) {
  const t = useTranslation()
  return <fieldset ref={containerRef} style={{minHeight}} disabled={disabled} className="min-w-0 space-y-3">
    <legend className="mb-2 text-sm">{label}</legend>
    {units.map(unit => {
      const description = <span className="flex items-start gap-3">
        {unit.imageUrl && <img src={unit.imageUrl} alt="" className="h-20 w-14 shrink-0 bg-wash object-contain"/>}
        <span className="min-w-0 break-words">
          <span className="block">{t(unit.name)}</span>
          <span className="mt-1 block text-xs text-muted">{t('單件')} {unit.inventoryId.split('-').at(-1)}</span>
        </span>
      </span>
      return <div key={unit.inventoryId} className="border border-line p-3">
        {onChange ? <Check checked={selected.includes(unit.inventoryId)} onChange={event => onChange(event.target.checked ? [...selected, unit.inventoryId] : selected.filter(id => id !== unit.inventoryId))}>{description}</Check> : description}
      </div>
    })}
  </fieldset>
}
