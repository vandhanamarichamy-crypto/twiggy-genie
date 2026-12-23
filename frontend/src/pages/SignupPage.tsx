import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertCircle, Loader2, UserPlus } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { ALLERGEN_OPTIONS, DIET_OPTIONS, SUPPORTED_CITIES } from '../types/api'

export function SignupPage() {
  const { signup } = useAuth()
  const navigate = useNavigate()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [city, setCity] = useState<string>('Bengaluru')
  const [address, setAddress] = useState('')
  const [diet, setDiet] = useState('veg')
  const [allergens, setAllergens] = useState<string[]>([])
  const [budget, setBudget] = useState('500')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const toggleAllergen = (value: string) => {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((item) => item !== value) : [...prev, value],
    )
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      await signup({
        name,
        email,
        password,
        city,
        delivery_address: address.trim() || null,
        diet,
        allergens,
        default_budget: budget.trim() ? Number(budget) : null,
      })
      navigate('/home', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Signup failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mx-auto max-w-xl px-4 py-10">
      <div className="rounded-3xl border border-stone-200 bg-white p-8 shadow-sm">
        <h1 className="font-display text-2xl font-extrabold text-stone-900">
          Create your Twiggy Genie account
        </h1>
        <p className="mt-1 text-sm text-stone-500">
          Your dietary rules &amp; allergens are enforced on every recommendation, cart update, and order.
        </p>

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="su-name" className="block text-xs font-semibold text-stone-700">
                Full name
              </label>
              <input
                id="su-name"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
                placeholder="Priya Nair"
              />
            </div>
            <div>
              <label htmlFor="su-email" className="block text-xs font-semibold text-stone-700">
                Email address
              </label>
              <input
                id="su-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
                placeholder="priya@example.com"
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="su-password" className="block text-xs font-semibold text-stone-700">
                Password (min 8 chars)
              </label>
              <input
                id="su-password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
              />
            </div>
            <div>
              <label htmlFor="su-city" className="block text-xs font-semibold text-stone-700">
                City
              </label>
              <select
                id="su-city"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="su-diet" className="block text-xs font-semibold text-stone-700">
                Dietary preference
              </label>
              <select
                id="su-diet"
                value={diet}
                onChange={(e) => setDiet(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
              >
                {DIET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="su-budget" className="block text-xs font-semibold text-stone-700">
                Default budget (₹)
              </label>
              <input
                id="su-budget"
                type="number"
                min={0}
                max={100000}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
              />
            </div>
          </div>

          <div>
            <label htmlFor="su-address" className="block text-xs font-semibold text-stone-700">
              Delivery address (optional)
            </label>
            <input
              id="su-address"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
              placeholder="Indiranagar 100 Feet Road"
            />
          </div>

          <div>
            <span className="block text-xs font-semibold text-stone-700">
              Allergens to strictly exclude
            </span>
            <div className="mt-2 flex flex-wrap gap-2">
              {ALLERGEN_OPTIONS.map(({ value, label }) => {
                const active = allergens.includes(value)
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => toggleAllergen(value)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold transition ring-1 ${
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
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-700 disabled:bg-orange-300"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />}
            Create Account
          </button>
        </form>

        <p className="mt-5 text-center text-xs text-stone-600">
          Already have an account?{' '}
          <Link to="/login" className="font-semibold text-orange-600 hover:underline">
            Log in
          </Link>
        </p>
      </div>
    </div>
  )
}
