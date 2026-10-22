import manifest from '../data/outfit-preview-catalog.json'
import bases from '../data/shop-model-catalog.json'
import combinations from '../data/female-belt-combinations.json'
import type { GarmentRole, Kimono, OutfitVariant } from './domain'

// These are new SKU IDs; never alias legacy catalogue IDs.
export const outfitPreviews = manifest.items.filter(item => item.userApproved).map(item => ({
  id: item.proposedNewKimonoId,
  role: item.role as GarmentRole,
  name: item.proposedDisplayName,
  image: item.role === 'FEMALE' ? combinations.combinations.find(v => v.kimonoId === item.proposedNewKimonoId && v.beltId === null)!.imageUrl : '/assets/outfit-previews-v1/' + item.outfitPreviewPath,
  beltDescription: item.illustratedBelt.description,
}))
export const neutralModels = Object.fromEntries(bases.items.map(item => [item.gender, '/assets/shop-model-bases-v1/' + item.imagePath])) as Record<GarmentRole, string>

export function outfitFor(role: GarmentRole, id = '') {
  return outfitPreviews.find(item => item.role === role && item.id === id)
}

export function outfitVariant(role: GarmentRole, id: string, beltId: string | null, garment?: Kimono): OutfitVariant | undefined {
  if (role !== 'FEMALE') return undefined
  const variants = garment?.outfitPreviews ?? combinations.combinations.filter(v => v.kimonoId === id)
  return variants.find(v => v.beltId === beltId)
}

export function outfitImage(role: GarmentRole, id: string, beltId: string | null, garment?: Kimono) {
  const preview = outfitFor(role, id)
  if (role === 'FEMALE') {
    const variants = garment?.outfitPreviews ?? combinations.combinations.filter(v => v.kimonoId === id)
    if (variants.length || beltId) return variants.find(v => v.beltId === beltId)?.imageUrl ?? null
  }
  return garment ? garment.outfitPreviewUrl ?? garment.imageUrl : preview?.image ?? null
}
