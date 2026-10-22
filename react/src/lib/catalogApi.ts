import { apiConfigured } from './api'
import { useResource } from './hooks'
import { exampleBelts, examplePlans } from '../data/catalog'
import { participantsFor, type Belt, type Participant, type Kimono, type PhotographyOption, type Plan } from './domain'

export type ApiPlan = Omit<Plan, 'city' | 'role' | 'price' | 'image' | 'additionalGuestPrice'> & { priceTwd: number; imageUrl: string; cities: string[]; storeIds: string[]; additionalGuestPriceTwd: number; currency: 'TWD' }
type ApiBelt = Omit<Belt, 'price' | 'category'> & { priceTwd: number }
export function adaptPlan(raw: ApiPlan): Plan {
  if (raw.currency !== 'TWD' || !Number.isSafeInteger(raw.priceTwd) || raw.priceTwd < 0 || !raw.cities?.length || !raw.storeIds?.length) throw new Error('方案資料格式不完整，請重新載入。')
  return { ...raw, city: raw.cities[0], role: 'FEMALE', price: raw.priceTwd, image: raw.imageUrl, additionalGuestPrice: raw.additionalGuestPriceTwd }
}
export const canonicalPlanId = (id: string | null | undefined) => id ? ({ 'example-classic': 'plan-classic', 'example-couple': 'plan-couple', 'example-formal': 'plan-outdoor', 'example-male': 'plan-classic' } as Record<string, string>)[id] ?? id : ''
export function usePlans(path = '/api/plans') { return useResource<Plan[]>(path, apiConfigured ? [] : examplePlans, undefined, true, value => (value as ApiPlan[]).map(adaptPlan)) }
export function usePlan(id: string | undefined) { return useResource<Plan | null>('/api/plans/' + encodeURIComponent(canonicalPlanId(id)), apiConfigured ? null : examplePlans.find(p => p.id === id) ?? null, undefined, !!id, value => adaptPlan(value as ApiPlan)) }
export function useBelts() { return useResource<Belt[]>('/api/belts', apiConfigured ? [] : exampleBelts, undefined, true, value => (value as ApiBelt[]).map(b => ({ ...b, price: b.priceTwd, category: 'BELT' }))) }
export function useKimonos(storeId = '') { return useResource<Kimono[]>('/api/kimonos' + (storeId ? '?storeId=' + encodeURIComponent(storeId) : ''), []) }
export function usePhotography(storeId = '') { return useResource<PhotographyOption[]>('/api/photography-options' + (storeId ? '?storeId=' + encodeURIComponent(storeId) : ''), []) }
export function selectedPlan(plans: Plan[], id: string | null) { return id ? plans.find(p => p.id === (apiConfigured ? canonicalPlanId(id) : id)) : plans[0] }
export function selectionQuery(plan: Plan, people: Participant[]) {
  const query = new URLSearchParams({ plan: plan.id })
  for (const person of people) {
    if (person.role === 'FEMALE' && person.beltId) query.set('belt', person.beltId)
    if (plan.kind === 'COUPLE') query.set(person.role === 'FEMALE' ? 'femaleKimono' : 'maleKimono', person.kimonoId)
    else { query.set('role', person.role); query.set('kimono', person.kimonoId) }
  }
  return query
}
export function selectionFromQuery(plan: Plan, query: URLSearchParams): Participant[] {
  return participantsFor(plan).map(person => {
    const role = plan.kind === 'COUPLE' ? person.role : query.get('role') === 'MALE' || query.get('plan') === 'example-male' ? 'MALE' : 'FEMALE'
    return { ...person, role, kimonoId: query.get(plan.kind === 'COUPLE' ? role === 'FEMALE' ? 'femaleKimono' : 'maleKimono' : 'kimono') ?? '', beltId: role === 'FEMALE' ? query.get('belt') || null : null }
  })
}
export function allowedBelts(plan: Plan, belts: Belt[]) {
  const ids = plan.optionalBeltIds ? [...plan.optionalBeltIds, ...(plan.includedBeltIds ?? [])] : null
  return ids ? belts.filter(b => ids.includes(b.id)) : belts
}
export function reconcileSelection(people: Participant[], plan: Plan, kimonos: Kimono[], belts: Belt[]) {
  const validBelts = allowedBelts(plan, belts)
  const next = people.map(p => ({ ...p, kimonoId: kimonos.some(k => k.id === p.kimonoId && k.gender === p.role) ? p.kimonoId : '', beltId: p.role === 'FEMALE' && validBelts.some(b => b.id === p.beltId) ? p.beltId : null }))
  return JSON.stringify(next) === JSON.stringify(people) ? people : next
}
