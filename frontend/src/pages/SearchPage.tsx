import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Filter, Loader2, Search } from 'lucide-react'
import { RestaurantCard } from '../components/RestaurantCard'
import { api } from '../services/api'
import { SUPPORTED_CITIES, SUPPORTED_CUISINES, type RestaurantSummary } from '../types/api'

export function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [query, setQuery] = useState(searchParams.get('q') || '')
  const [city, setCity] = useState(searchParams.get('city') || '')
  const [cuisine, setCuisine] = useState(searchParams.get('cuisine') || '')
  const [minRating, setMinRating] = useState(searchParams.get('min_rating') || '')
  const [maxPriceBand, setMaxPriceBand] = useState(searchParams.get('max_price_band') || '')
  const [maxEta, setMaxEta] = useState(searchParams.get('max_eta') || '')
  const [openOnly, setOpenOnly] = useState(searchParams.get('open_only') !== 'false')

  const [results, setResults] = useState<RestaurantSummary[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const runSearch = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.searchRestaurants({
        q: query.trim() || undefined,
        city: city || undefined,
        cuisine: cuisine || undefined,
        min_rating: minRating ? Number(minRating) : undefined,
        max_price_band: maxPriceBand ? Number(maxPriceBand) : undefined,
        max_eta_minutes: maxEta ? Number(maxEta) : undefined,
        is_open: openOnly ? true : undefined,
        limit: 40,
      })
      setResults(res.restaurants)
      setTotal(res.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    runSearch()
  }, [city, cuisine, minRating, maxPriceBand, maxEta, openOnly])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const next = new URLSearchParams()
    if (query.trim()) next.set('q', query.trim())
    if (city) next.set('city', city)
    if (cuisine) next.set('cuisine', cuisine)
    setSearchParams(next)
    runSearch()
  }

  const resetFilters = () => {
    setQuery('')
    setCity('')
    setCuisine('')
    setMinRating('')
    setMaxPriceBand('')
    setMaxEta('')
    setOpenOnly(true)
    setSearchParams({})
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-extrabold text-stone-900 sm:text-3xl">
            Explore Restaurants
          </h1>
          <p className="text-sm text-stone-500">
            Powered by the real dataset of 120 restaurants across 6 cities.
          </p>
        </div>
        <span className="rounded-full bg-stone-100 px-3 py-1 text-xs font-semibold text-stone-700">
          {total} restaurant{total === 1 ? '' : 's'} found
        </span>
      </div>

      {/* Filter panel */}
      <form
        onSubmit={handleSubmit}
        className="mt-6 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
      >
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="absolute left-3.5 top-3 h-4 w-4 text-stone-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search restaurant name, cuisine, city, or ID (e.g. R001)..."
              className="w-full rounded-xl border border-stone-300 py-2.5 pl-10 pr-3 text-sm outline-none focus:border-[#C8102E] dark:focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:ring-[#4A1C26]"
            />
          </div>
          <button
            type="submit"
            className="rounded-xl bg-[#C8102E] dark:bg-[#C8102E] px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26]"
          >
            Search
          </button>
        </div>

        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium"
          >
            <option value="">All cities</option>
            {SUPPORTED_CITIES.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>

          <select
            value={cuisine}
            onChange={(e) => setCuisine(e.target.value)}
            className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium"
          >
            <option value="">All cuisines</option>
            {SUPPORTED_CUISINES.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>

          <select
            value={minRating}
            onChange={(e) => setMinRating(e.target.value)}
            className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium"
          >
            <option value="">Any rating</option>
            <option value="4.5">4.5+ stars</option>
            <option value="4.0">4.0+ stars</option>
            <option value="3.5">3.5+ stars</option>
          </select>

          <select
            value={maxPriceBand}
            onChange={(e) => setMaxPriceBand(e.target.value)}
            className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium"
          >
            <option value="">Any price band</option>
            <option value="1">₹ (Budget)</option>
            <option value="2">₹₹ (Moderate)</option>
            <option value="3">₹₹₹ (Premium)</option>
          </select>

          <select
            value={maxEta}
            onChange={(e) => setMaxEta(e.target.value)}
            className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium"
          >
            <option value="">Any ETA</option>
            <option value="30">Under 30 min</option>
            <option value="40">Under 40 min</option>
            <option value="50">Under 50 min</option>
          </select>

          <div className="flex items-center justify-between gap-2 px-1">
            <label className="flex items-center gap-1.5 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={openOnly}
                onChange={(e) => setOpenOnly(e.target.checked)}
                className="accent-[#C8102E]"
              />
              Open only
            </label>
            <button
              type="button"
              onClick={resetFilters}
              className="text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline"
            >
              Reset
            </button>
          </div>
        </div>
      </form>

      {error && (
        <div className="mt-5 rounded-xl bg-red-50 p-4 text-sm text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16 text-sm text-stone-500">
          <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" /> Searching restaurants...
        </div>
      ) : results.length === 0 ? (
        <div className="mt-8 rounded-2xl border border-dashed border-stone-300 bg-white py-16 text-center">
          <Filter className="mx-auto h-8 w-8 text-stone-300" />
          <p className="mt-3 font-medium text-stone-700">No restaurants match your filters</p>
          <button
            type="button"
            onClick={resetFilters}
            className="mt-2 text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline"
          >
            Clear filters
          </button>
        </div>
      ) : (
        <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {results.map((r) => (
            <RestaurantCard key={r.id} restaurant={r} />
          ))}
        </div>
      )}
    </div>
  )
}
