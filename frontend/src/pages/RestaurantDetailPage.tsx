import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Clock, Loader2, MapPin, ShieldAlert, Star } from 'lucide-react'
import { DishCard } from '../components/DishCard'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { api } from '../services/api'
import type { MenuResponse } from '../types/api'

export function RestaurantDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const { user } = useAuth()
  const { addItem, openDrawer } = useCart()

  const [menu, setMenu] = useState<MenuResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [queryInput, setQueryInput] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [maxPrice, setMaxPrice] = useState('')
  const [maxSpice, setMaxSpice] = useState('')
  const [jainOnly, setJainOnly] = useState(false)
  const [safeOnly, setSafeOnly] = useState(true)

  const requestIdRef = useRef(0)

  // Debounce menu dish search input to avoid noisy requests.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(queryInput.trim())
    }, 250)
    return () => window.clearTimeout(timer)
  }, [queryInput])

  // AbortController + requestId guard prevents stale responses overwriting filters (BUG 03).
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    const reqId = ++requestIdRef.current
    setLoading(true)
    setError(null)

    api
      .getMenu(
        id,
        {
          q: debouncedQuery || undefined,
          max_price: maxPrice ? Number(maxPrice) : undefined,
          max_spice: maxSpice ? Number(maxSpice) : undefined,
          jain_only: jainOnly || undefined,
          safe_only: safeOnly,
        },
        { signal: controller.signal },
      )
      .then((res) => {
        if (reqId !== requestIdRef.current || controller.signal.aborted) return
        setMenu(res)
      })
      .catch((err: unknown) => {
        if (
          reqId !== requestIdRef.current ||
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === 'AbortError')
        ) {
          return
        }
        setError(err instanceof Error ? err.message : 'Failed to load restaurant menu.')
      })
      .finally(() => {
        if (reqId === requestIdRef.current && !controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => controller.abort()
  }, [id, maxPrice, maxSpice, jainOnly, safeOnly, debouncedQuery])

  const handleAdd = async (dishId: string) => {
    const updated = await addItem(dishId, 1)
    if (updated) {
      openDrawer()
    }
  }

  // Navigate back preserving exact search URL state when coming from Explore Restaurants (BUG 05).
  const handleBackToSearch = () => {
    if (window.history.length > 1) {
      navigate(-1)
    } else {
      navigate('/search')
    }
  }

  if (loading && !menu) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center text-sm text-stone-500">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" /> Loading menu...
      </div>
    )
  }

  if (error && !menu) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-12">
        <button
          type="button"
          onClick={handleBackToSearch}
          className="inline-flex items-center gap-1 text-sm font-semibold text-[#C8102E] dark:text-[#FF9AAB]"
        >
          <ArrowLeft className="h-4 w-4" /> Back to search
        </button>
        <div className="mt-4 rounded-2xl bg-red-50 p-5 text-sm text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      </div>
    )
  }

  if (!menu) return null

  const { restaurant, guardrail_notes, dishes, filtered_out_count } = menu

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <button
        type="button"
        onClick={handleBackToSearch}
        className="inline-flex items-center gap-1 text-xs font-semibold text-stone-600 hover:text-[#C8102E] dark:text-[#FF9AAB]"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back to search
      </button>

      {/* Restaurant hero card */}
      <div className="mt-4 rounded-3xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-[#FFF1F3] px-2.5 py-0.5 text-xs font-semibold text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]">
                {restaurant.cuisine}
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  restaurant.is_open ? 'bg-emerald-600 text-white' : 'bg-stone-800 text-white'
                }`}
              >
                {restaurant.is_open ? 'Open now' : 'Closed — not accepting orders'}
              </span>
            </div>
            <h1 className="mt-2 font-display text-2xl font-extrabold text-stone-900 sm:text-3xl">
              {restaurant.name}
            </h1>
            <p className="mt-1.5 max-w-2xl text-sm text-stone-600">{restaurant.description}</p>
            <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-stone-600">
              <span className="flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5 text-[#C8102E]" />
                {restaurant.city}
              </span>
              <span className="flex items-center gap-1">
                <Clock className="h-3.5 w-3.5 text-[#C8102E]" />
                Estimated delivery: {restaurant.eta.eta_minutes} minutes ({restaurant.eta.prep_minutes} min preparation • {restaurant.eta.travel_minutes} min travel)
              </span>
              <span>Hours: {restaurant.open_hours}</span>
            </div>
          </div>

          <div className="flex items-center gap-1 rounded-2xl bg-emerald-50 px-3.5 py-2 font-display text-lg font-extrabold text-emerald-700 ring-1 ring-emerald-200">
            <Star className="h-5 w-5 fill-emerald-600 text-emerald-600" />
            {restaurant.rating.toFixed(1)}
          </div>
        </div>

        {guardrail_notes.length > 0 && (
          <div className="mt-4 space-y-1.5 rounded-xl bg-amber-50 p-3 text-xs text-amber-900 ring-1 ring-amber-200">
            {guardrail_notes.map((note, idx) => (
              <div key={idx} className="flex items-start gap-2">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{note}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Menu filter bar */}
      <div className="mt-6 flex flex-wrap items-center gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
        <label htmlFor="menu-dish-search" className="sr-only">
          Search dishes on this menu
        </label>
        <input
          id="menu-dish-search"
          type="search"
          value={queryInput}
          onChange={(e) => setQueryInput(e.target.value)}
          placeholder="Search dishes on this menu..."
          className="min-w-48 flex-1 rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3]"
        />
        <select
          aria-label="Filter menu by maximum price"
          value={maxPrice}
          onChange={(e) => setMaxPrice(e.target.value)}
          className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
        >
          <option value="">Any price</option>
          <option value="200">Under ₹200</option>
          <option value="300">Under ₹300</option>
          <option value="500">Under ₹500</option>
        </select>
        <select
          aria-label="Filter menu by spice level"
          value={maxSpice}
          onChange={(e) => setMaxSpice(e.target.value)}
          className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
        >
          <option value="">Any spice</option>
          <option value="1">Very mild (≤1)</option>
          <option value="2">Mild (≤2)</option>
          <option value="3">Medium (≤3)</option>
        </select>
        <label className="flex items-center gap-1.5 text-xs font-medium text-stone-700">
          <input
            type="checkbox"
            checked={jainOnly}
            onChange={(e) => setJainOnly(e.target.checked)}
            className="accent-emerald-600"
          />
          Jain only
        </label>
        {user && (
          <label className="flex items-center gap-1.5 text-xs font-medium text-stone-700">
            <input
              type="checkbox"
              checked={safeOnly}
              onChange={(e) => setSafeOnly(e.target.checked)}
              className="accent-[#C8102E]"
            />
            Hide unsafe ({filtered_out_count})
          </label>
        )}
      </div>

      {error && (
        <div role="alert" className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      {/* Dish grid */}
      <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {dishes.map((dish) => (
          <DishCard
            key={dish.id}
            dish={dish}
            restaurantOpen={restaurant.is_open}
            canOrder={Boolean(user)}
            onAdd={handleAdd}
          />
        ))}
      </div>

      {!user && (
        <div className="mt-6 rounded-2xl border border-[#F2CBD2] bg-[#FFF1F3] p-4 text-center text-sm text-[#A30D26] dark:border-[#3F3F48] dark:bg-[#242429] dark:text-[#F0F0F3]">
          <Link to="/login" className="font-bold underline">Log in</Link> or{' '}
          <Link to="/signup" className="font-bold underline">sign up</Link> to filter with your dietary profile and add dishes to your cart.
        </div>
      )}
    </div>
  )
}
