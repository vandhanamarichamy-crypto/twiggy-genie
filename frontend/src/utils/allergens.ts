const READABLE_ALLERGEN_LABELS: Record<string, string> = {
  dairy: 'Dairy',
  egg: 'Egg',
  gluten: 'Gluten',
  peanut: 'Peanut',
  shellfish: 'Shellfish',
  soy: 'Soy',
  tree_nut: 'Tree Nuts',
}

export function formatAllergenLabel(allergen: string): string {
  const key = (allergen || '').trim().toLowerCase()
  if (READABLE_ALLERGEN_LABELS[key]) return READABLE_ALLERGEN_LABELS[key]
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase())
}

export function formatAllergenList(allergens: string[]): string {
  return allergens.map(formatAllergenLabel).join(', ')
}

export function formatDeliveryDestination(address: string, city: string): string {
  const cleanAddr = (address || '').trim()
  const cleanCity = (city || '').trim()
  if (!cleanAddr) return cleanCity
  if (!cleanCity) return cleanAddr
  const escaped = cleanCity.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  if (new RegExp(`\\b${escaped}\\b`, 'i').test(cleanAddr)) {
    return cleanAddr
  }
  return `${cleanAddr}, ${cleanCity}`
}
