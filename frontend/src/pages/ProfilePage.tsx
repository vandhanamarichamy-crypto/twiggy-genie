import { useState } from 'react'
import { CheckCircle2, Loader2, Save } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { api } from '../services/api'
import { ALLERGEN_OPTIONS, DIET_OPTIONS, SUPPORTED_CITIES, type DietType } from '../types/api'

export function ProfilePage() {
  const { user, setUser } = useAuth()
  const [name, setName] = useState(user?.name || '')
  const [city, setCity] = useState(user?.city || 'Bengaluru')
  const [address, setAddress] = useState(user?.delivery_address || '')
  const [lat, setLat] = useState(user?.lat !== null && user?.lat !== undefined ? String(user.lat) : '')
  const [lng, setLng] = useState(user?.lng !== null && user?.lng !== undefined ? String(user.lng) : '')
  const [diet, setDiet] = useState(user?.diet || 'veg')
  const [allergens, setAllergens] = useState<string[]>(user?.allergens || [])
  const [budget, setBudget] = useState(
    user?.default_budget !== null && user?.default_budget !== undefined ? String(user.default_budget) : '',
  )
  const [saving, setSaving] = useState(false)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const toggleAllergen = (value: string) => {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((item) => item !== value) : [...prev, value],
    )
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    setSavedMsg(null)
    try {
      const updated = await api.updateProfile({
        name: name.trim(),
        city,
        delivery_address: address.trim() || null,
        lat: lat.trim() ? Number(lat) : null,
        lng: lng.trim() ? Number(lng) : null,
        diet: diet as 'veg' | 'nonveg' | 'jain' | 'egg',
        allergens,
        default_budget: budget.trim() ? Number(budget) : null,
      })
      setUser(updated)
      setSavedMsg('Profile preferences saved! Future recommendations & safety checks will use them immediately.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update profile.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <div className="rounded-3xl border border-stone-200 bg-white p-8 shadow-sm">
        <h1 className="font-display text-2xl font-extrabold text-stone-900">Profile &amp; Food Safety</h1>
        <p className="mt-1 text-sm text-stone-500">{user?.email}</p>

        {savedMsg && (
          <div className="mt-4 flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-xs text-emerald-800 ring-1 ring-emerald-200">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{savedMsg}</span>
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSave} className="mt-6 space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-stone-700">Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-stone-700">City</label>
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-stone-700">Delivery address</label>
            <input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="House/Flat, Street, Area"
              className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm"
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-stone-700">Latitude (optional, for exact Haversine ETA)</label>
              <input
                type="number"
                step="any"
                value={lat}
                onChange={(e) => setLat(e.target.value)}
                placeholder="12.9716"
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-stone-700">Longitude (optional)</label>
              <input
                type="number"
                step="any"
                value={lng}
                onChange={(e) => setLng(e.target.value)}
                placeholder="77.5946"
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm"
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-stone-700">Diet preference</label>
              <select
                value={diet}
                onChange={(e) => setDiet(e.target.value as DietType)}
                className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm"
              >
                {DIET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-stone-700">Default budget (₹)</label>
              <input
                type="number"
                min={0}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <span className="block text-xs font-semibold text-stone-700">Excluded allergens</span>
            <div className="mt-2 flex flex-wrap gap-2">
              {ALLERGEN_OPTIONS.map(({ value, label }) => {
                const active = allergens.includes(value)
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => toggleAllergen(value)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 transition ${
                      active
                        ? 'bg-red-600 text-white ring-red-600'
                        : 'bg-stone-50 text-stone-700 ring-stone-200 hover:bg-stone-100'
                    }`}
                  >
                    {label}
                  </button>
                )
              })}
            </div>
          </div>

          <button
            type="submit"
            disabled={saving}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white transition hover:bg-orange-700 disabled:bg-orange-300"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            Save Profile
          </button>
        </form>
      </div>
    </div>
  )
}
