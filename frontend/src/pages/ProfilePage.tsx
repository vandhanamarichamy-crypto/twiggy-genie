import { useState } from 'react'
import { CheckCircle2, Loader2, Save, Settings } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { api } from '../services/api'
import {
  ALLERGEN_OPTIONS,
  DIET_OPTIONS,
  SUPPORTED_CITIES,
  SUPPORTED_CUISINES,
  type DietChoice,
} from '../types/api'

export function ProfilePage() {
  const { user, setUser } = useAuth()
  const prefs = user?.food_preferences || {}

  const [name, setName] = useState(user?.name || '')
  const [city, setCity] = useState(user?.city || 'Bengaluru')
  const [address, setAddress] = useState(user?.delivery_address || '')
  const [lat, setLat] = useState(user?.lat !== null && user?.lat !== undefined ? String(user.lat) : '')
  const [lng, setLng] = useState(user?.lng !== null && user?.lng !== undefined ? String(user.lng) : '')
  const [diet, setDiet] = useState<DietChoice>(user?.is_vegan ? 'vegan' : user?.diet || 'veg')
  const [allergens, setAllergens] = useState<string[]>(user?.allergens || [])
  const [cuisines, setCuisines] = useState<string[]>(
    Array.isArray(prefs.preferred_cuisines) ? (prefs.preferred_cuisines as string[]) : [],
  )
  const [favDishes, setFavDishes] = useState<string>(
    Array.isArray(prefs.favorite_dishes) ? (prefs.favorite_dishes as string[]).join(', ') : '',
  )
  const [budget, setBudget] = useState(
    user?.default_budget !== null && user?.default_budget !== undefined
      ? String(user.default_budget)
      : '',
  )
  const [saving, setSaving] = useState(false)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const toggleItem = (
    value: string,
    list: string[],
    setter: React.Dispatch<React.SetStateAction<string[]>>,
  ) => {
    setter(list.includes(value) ? list.filter((item) => item !== value) : [...list, value])
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    setSavedMsg(null)
    try {
      const favoriteList = favDishes
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 15)

      const updated = await api.updateProfile({
        name: name.trim(),
        city,
        delivery_address: address.trim() || null,
        lat: lat.trim() ? Number(lat) : null,
        lng: lng.trim() ? Number(lng) : null,
        diet: diet === 'vegan' ? 'veg' : diet,
        is_vegan: diet === 'vegan',
        allergens,
        default_budget: budget.trim() ? Number(budget) : null,
        food_preferences: {
          ...prefs,
          vegan: diet === 'vegan',
          preferred_cuisines: cuisines,
          favorite_dishes: favoriteList,
        },
        onboarding_completed: true,
      })
      setUser(updated)
      setSavedMsg(
        'Settings saved! Future Genie recommendations, menus, and cart safety checks will use them immediately.',
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update settings.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <div className="rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-8 shadow-sm">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]">
            <Settings className="h-5 w-5" />
          </span>
          <div>
            <h1 className="font-display text-2xl font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
              Profile &amp; Settings
            </h1>
            <p className="text-xs text-[#5A464C] dark:text-[#C4C4CC]">
              {user?.email}
              {user?.email_verified !== false && (
                <span className="ml-2 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                  Verified
                </span>
              )}
            </p>
          </div>
        </div>

        {savedMsg && (
          <div className="mt-5 flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-xs text-emerald-800 ring-1 ring-emerald-200">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{savedMsg}</span>
          </div>
        )}

        {error && (
          <div className="mt-5 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSave} className="mt-6 space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                Name
              </label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                minLength={2}
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                City
              </label>
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
              Delivery address
            </label>
            <input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="House/Flat, Street, Area"
              className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                Latitude (optional, for Haversine ETA)
              </label>
              <input
                type="number"
                step="any"
                value={lat}
                onChange={(e) => setLat(e.target.value)}
                placeholder="12.9716"
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                Longitude (optional)
              </label>
              <input
                type="number"
                step="any"
                value={lng}
                onChange={(e) => setLng(e.target.value)}
                placeholder="77.5946"
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                Dietary preference
              </label>
              <select
                value={diet}
                onChange={(e) => setDiet(e.target.value as DietChoice)}
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              >
                {DIET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              {diet === 'vegan' && (
                <p className="mt-1 text-[10px] text-[#C8102E] dark:text-[#F0F0F3]">
                  Vegan automatically excludes meat, egg, dairy, and unverified allergens.
                </p>
              )}
            </div>
            <div>
              <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
                Default budget (₹)
              </label>
              <input
                type="number"
                min={0}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <span className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
              Excluded allergies
            </span>
            <div className="mt-2 flex flex-wrap gap-2">
              {ALLERGEN_OPTIONS.map(({ value, label }) => {
                const active = allergens.includes(value)
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => toggleItem(value, allergens, setAllergens)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 transition ${
                      active
                        ? 'bg-rose-600 text-white ring-rose-600'
                        : 'bg-[var(--tg-surface-muted)] text-[#24171B] ring-[var(--tg-border)] hover:border-[#C8102E] dark:text-[#C4C4CC]'
                    }`}
                  >
                    {label}
                  </button>
                )
              })}
            </div>
          </div>

          <div>
            <span className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
              Preferred cuisines
            </span>
            <div className="mt-2 flex flex-wrap gap-2">
              {SUPPORTED_CUISINES.map((c) => {
                const active = cuisines.includes(c)
                return (
                  <button
                    key={c}
                    type="button"
                    onClick={() => toggleItem(c, cuisines, setCuisines)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 transition ${
                      active
                        ? 'bg-[#C8102E] text-white ring-[#C8102E] dark:bg-[#C8102E] dark:ring-[#C8102E]'
                        : 'bg-[var(--tg-surface-muted)] text-[#24171B] ring-[var(--tg-border)] hover:border-[#C8102E] dark:text-[#C4C4CC]'
                    }`}
                  >
                    {c}
                  </button>
                )
              })}
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]">
              Favourite dishes (comma-separated, optional)
            </label>
            <input
              value={favDishes}
              onChange={(e) => setFavDishes(e.target.value)}
              placeholder="Idli Sambar, Masala Dosa, Pani Puri"
              className="mt-1 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2 text-sm"
            />
          </div>

          <button
            type="submit"
            disabled={saving}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-2.5 text-sm font-bold text-white transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            {saving ? 'Saving settings...' : 'Save Settings'}
          </button>
        </form>
      </div>
    </div>
  )
}
