export type RentalUnit = {inventoryId: string; name: string; imageUrl?: string}

// Keep the submitted selection tied to the latest outstanding items, including
// after a partial return or a switch to another booking.
export function rentalSelection(outstanding: string[], selected: string[]) {
  const allowed = new Set(outstanding)
  return [...new Set(selected)].filter(id => allowed.has(id))
}
