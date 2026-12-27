import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  ChevronLeft,
  ChevronRight,
  Filter,
  RefreshCw,
  Search,
  WifiOff,
} from 'lucide-react'
import { RestaurantCard } from '../components/RestaurantCard'
import { api } from '../services/api'
import { SUPPORTED_CITIES, SUPPORTED_CUISINES, type RestaurantSummary } from '../types/api'

const PAGE_SIZE = 20

function RestaurantSkeletonGrid() {
  return (
    <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-4" aria-hidden="true">
      {Array.from({ length: 8 }).map((_, idx) => (
        <div
          key={idx}
          className="overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm"
        >
          <div className="h-28 animate-pulse bg-stone-200" />
          <div className="space-y-2.5 p-4">
            <div className="h-4 w-3/4 animate-pulse rounded bg-stone-200" />
            <div className="h-3 w-1/2 animate-pulse rounded bg-stone-100" />
            <div className="h-3 w-full animate-pulse rounded bg-stone-100" />
            <div className="h-3 w-2/3 animate-pulse rounded bg-stone-100" />
          </div>
        </div>
      ))}
    </div>
  )
}

export function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()

  // Derive filter state directly from URL query params so Back/Forward,
  // direct shared links, and page refreshes restore exact search state.
  const urlQuery = searchParams.get('q') || ''
  const city = searchParams.get('city') || ''
  const cuisine = searchParams.get('cuisine') || ''
  const minRating = searchParams.get('min_rating') || ''
  const maxPriceBand = searchParams.get('max_price_band') || ''
  const maxEta = searchParams.get('max_eta') || ''
  const openOnly = searchParams.get('open_only') !== 'false'
  const pageRaw = Number(searchParams.get('page') || '1')
  const page = Number.isFinite(pageRaw) && pageRaw >= 1 ? Math.floor(pageRaw) : 1

  const [queryInput, setQueryInput] = useState(urlQuery)
  const [results, setResults] = useState<RestaurantSummary[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [retryToken, setRetryToken] = useState(0)

  // Track latest request ID & AbortController to eliminate race conditions (BUG 03).
  const activeRequestIdRef = useRef(0)
  const abortControllerRef = useRef<AbortController | null>(null)
  const debounceTimerRef = useRef<number | null>(null)

  // Sync local text input if URL changes via browser Back/Forward or Reset.
  useEffect(() => {
    setQueryInput(urlQuery)
  }, [urlQuery])

  const updateUrlParams = (patch: Record<string, string | number | boolean | null>, resetPage = true) => {
    if (debounceTimerRef.current && !('q' in patch)) {
      window.clearTimeout(debounceTimerRef.current)
      debounceTimerRef.current = null
    }
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [key, val] of Object.entries(patch)) {
          if (val === null || val === '' || (key === 'open_only' && val === true)) {
            next.delete(key)
          } else {
            next.set(key, String(val))
          }
        }
        if (resetPage) {
          next.delete('page')
        } else if (next.get('page') === '1') {
          next.delete('page')
        }
        return next
      },
      { replace: false },
    )
  }

  // Debounce text typing (250ms) and commit to URL (resetting page to 1).
  useEffect(() => {
    if (queryInput.trim() === urlQuery.trim()) return
    if (debounceTimerRef.current) {
      window.clearTimeout(debounceTimerRef.current)
    }
    debounceTimerRef.current = window.setTimeout(() => {
      updateUrlParams({ q: queryInput.trim() || null }, true)
    }, 250)
    return () => {
      if (debounceTimerRef.current) {
        window.clearTimeout(debounceTimerRef.current)
      }
    }
  }, [queryInput])

  // Fetch restaurants strictly from latest URL params with AbortController + requestId guard.
  useEffect(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
    }
    const controller = new AbortController()
    abortControllerRef.current = controller
    const requestId = ++activeRequestIdRef.current

    setLoading(true)
    setError(null)

    const offset = (page - 1) * PAGE_SIZE
    api
      .searchRestaurants(
        {
          q: urlQuery.trim() || undefined,
          city: city || undefined,
          cuisine: cuisine || undefined,
          min_rating: minRating ? Number(minRating) : undefined,
          max_price_band: maxPriceBand ? Number(maxPriceBand) : undefined,
          max_eta_minutes: maxEta ? Number(maxEta) : undefined,
          is_open: openOnly ? true : undefined,
          limit: PAGE_SIZE,
          offset,
        },
        { signal: controller.signal },
      )
      .then((res) => {
        if (requestId !== activeRequestIdRef.current || controller.signal.aborted) return
        setResults(res.restaurants)
        setTotal(res.total)
        setError(null)
      })
      .catch((err: unknown) => {
        if (
          requestId !== activeRequestIdRef.current ||
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === 'AbortError')
        ) {
          return
        }
        setResults([])
        setTotal(0)
        setError(err instanceof Error ? err.message : 'Search failed. Please try again.')
      })
      .finally(() => {
        if (requestId === activeRequestIdRef.current && !controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => {
      controller.abort()
    }
  }, [urlQuery, city, cuisine, minRating, maxPriceBand, maxEta, openOnly, page, retryToken])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (debounceTimerRef.current) {
      window.clearTimeout(debounceTimerRef.current)
    }
    updateUrlParams({ q: queryInput.trim() || null }, true)
    setRetryToken((n) => n + 1)
  }

  const resetFilters = () => {
    if (debounceTimerRef.current) {
      window.clearTimeout(debounceTimerRef.current)
    }
    setQueryInput('')
    setSearchParams({})
  }

  const totalCount = total ?? 0
  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE))
  const startItem = totalCount === 0 ? 0 : (page - 1) * PAGE_SIZE + 1
  const endItem = Math.min(page * PAGE_SIZE, totalCount)

  // If URL page exceeds available pages after filtering, clamp smoothly back to last valid page.
  useEffect(() => {
    if (!loading && !error && total !== null && page > totalPages) {
      updateUrlParams({ page: totalPages > 1 ? totalPages : null }, false)
    }
  }, [loading, error, total, page, totalPages])

  const goToPage = (target: number) => {
    const clamped = Math.max(1, Math.min(totalPages, target))
    updateUrlParams({ page: clamped > 1 ? clamped : null }, false)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  // Compute compact page window (always includes 1, last, and current ±1).
  const pageNumbers: (number | 'ellipsis')[] = []
  for (let p = 1; p <= totalPages; p += 1) {
    if (p === 1 || p === totalPages || Math.abs(p - page) <= 1) {
      pageNumbers.push(p)
    } else if (pageNumbers[pageNumbers.length - 1] !== 'ellipsis') {
      pageNumbers.push('ellipsis')
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-extrabold text-stone-900 sm:text-3xl">
            Explore Restaurants
          </h1>
          <p className="text-sm text-stone-500">
            Browse verified restaurants across 6 cities with profile-aware safety filtering.
          </p>
        </div>
        <span
          aria-live="polite"
          className="rounded-full bg-stone-100 px-3 py-1 text-xs font-semibold text-stone-700"
        >
          {loading
            ? 'Updating results…'
            : error
              ? 'Unable to load count'
              : totalCount === 0
                ? '0 restaurants found'
                : `Showing ${startItem}–${endItem} of ${totalCount} restaurant${totalCount === 1 ? '' : 's'}`}
        </span>
      </div>

      {/* Filter panel */}
      <form
        onSubmit={handleSubmit}
        className="mt-6 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
        aria-label="Restaurant search and filters"
      >
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <label htmlFor="search-query-input" className="sr-only">
              Search restaurant name, cuisine, city, or ID
            </label>
            <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-stone-400" />
            <input
              id="search-query-input"
              type="search"
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder="Search restaurant name, cuisine, city, or ID (e.g. R001)..."
              className="w-full rounded-xl border border-stone-300 py-2.5 pl-10 pr-3 text-sm outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
            />
          </div>
          <button
            type="submit"
            className="rounded-xl bg-[#C8102E] px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-[#A30D26]"
          >
            Search
          </button>
        </div>

        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div>
            <label htmlFor="filter-city" className="mb-1 block text-[11px] font-semibold text-stone-600">
              City
            </label>
            <select
              id="filter-city"
              aria-label="Filter by city"
              value={city}
              onChange={(e) => updateUrlParams({ city: e.target.value || null })}
              className="w-full rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
            >
              <option value="">All cities</option>
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="filter-cuisine" className="mb-1 block text-[11px] font-semibold text-stone-600">
              Cuisine
            </label>
            <select
              id="filter-cuisine"
              aria-label="Filter by cuisine"
              value={cuisine}
              onChange={(e) => updateUrlParams({ cuisine: e.target.value || null })}
              className="w-full rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
            >
              <option value="">All cuisines</option>
              {SUPPORTED_CUISINES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="filter-rating" className="mb-1 block text-[11px] font-semibold text-stone-600">
              Minimum rating
            </label>
            <select
              id="filter-rating"
              aria-label="Filter by minimum rating"
              value={minRating}
              onChange={(e) => updateUrlParams({ min_rating: e.target.value || null })}
              className="w-full rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
            >
              <option value="">Any rating</option>
              <option value="4.5">4.5+ stars</option>
              <option value="4.0">4.0+ stars</option>
              <option value="3.5">3.5+ stars</option>
            </select>
          </div>

          <div>
            <label htmlFor="filter-price-band" className="mb-1 block text-[11px] font-semibold text-stone-600">
              Price band
            </label>
            <select
              id="filter-price-band"
              aria-label="Filter by price band"
              value={maxPriceBand}
              onChange={(e) => updateUrlParams({ max_price_band: e.target.value || null })}
              className="w-full rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
            >
              <option value="">Any price band</option>
              <option value="1">₹ (Budget)</option>
              <option value="2">₹₹ (Moderate)</option>
              <option value="3">₹₹₹ (Premium)</option>
            </select>
          </div>

          <div>
            <label htmlFor="filter-eta" className="mb-1 block text-[11px] font-semibold text-stone-600">
              Maximum ETA
            </label>
            <select
              id="filter-eta"
              aria-label="Filter by maximum delivery ETA"
              value={maxEta}
              onChange={(e) => updateUrlParams({ max_eta: e.target.value || null })}
              className="w-full rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
            >
              <option value="">Any ETA</option>
              <option value="30">Under 30 min</option>
              <option value="40">Under 40 min</option>
              <option value="50">Under 50 min</option>
            </select>
          </div>

          <div className="flex items-end justify-between gap-2 pb-1.5">
            <label className="flex items-center gap-1.5 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={openOnly}
                onChange={(e) => updateUrlParams({ open_only: e.target.checked })}
                className="accent-[#C8102E]"
              />
              Open only
            </label>
            <button
              type="button"
              onClick={resetFilters}
              className="text-xs font-semibold text-[#C8102E] hover:underline dark:text-[#FF9AAB]"
            >
              Reset
            </button>
          </div>
        </div>
      </form>

      {/* Network/API failure state (clearly separated from zero results!) */}
      {error && !loading ? (
        <div
          role="alert"
          className="mt-6 flex flex-col items-center justify-center rounded-2xl border border-red-200 bg-red-50 px-6 py-12 text-center"
        >
          <WifiOff className="h-8 w-8 text-red-500" />
          <p className="mt-3 text-sm font-bold text-red-800">Could not load restaurants</p>
          <p className="mt-1 max-w-md text-xs text-red-700">{error}</p>
          <button
            type="button"
            onClick={() => setRetryToken((n) => n + 1)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-[#C8102E] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#A30D26]"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Retry
          </button>
        </div>
      ) : loading ? (
        <RestaurantSkeletonGrid />
      ) : results.length === 0 ? (
        <div className="mt-8 rounded-2xl border border-dashed border-stone-300 bg-white py-16 text-center">
          <Filter className="mx-auto h-8 w-8 text-stone-300" />
          <p className="mt-3 font-medium text-stone-700">No restaurants match your filters</p>
          <p className="mt-1 text-xs text-stone-500">
            Try clearing a filter or broadening your search.
          </p>
          <button
            type="button"
            onClick={resetFilters}
            className="mt-3 text-xs font-semibold text-[#C8102E] hover:underline dark:text-[#FF9AAB]"
          >
            Clear filters
          </button>
        </div>
      ) : (
        <>
          <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {results.map((r) => (
              <RestaurantCard key={r.id} restaurant={r} />
            ))}
          </div>

          {/* Server-side Pagination */}
          {totalPages > 1 && (
            <nav
              aria-label="Restaurant results pagination"
              className="mt-8 flex flex-wrap items-center justify-between gap-4 border-t border-stone-200 pt-5"
            >
              <p className="text-xs text-stone-600">
                Showing <strong>{startItem}–{endItem}</strong> of <strong>{totalCount}</strong> restaurants
              </p>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => goToPage(page - 1)}
                  className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 transition hover:bg-stone-50 disabled:cursor-not-allowed disabled:opacity-45"
                  aria-label="Previous page"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Previous
                </button>

                {pageNumbers.map((item, idx) =>
                  item === 'ellipsis' ? (
                    <span key={`e-${idx}`} className="px-2 text-xs text-stone-400">
                      …
                    </span>
                  ) : (
                    <button
                      key={item}
                      type="button"
                      onClick={() => goToPage(item)}
                      aria-current={item === page ? 'page' : undefined}
                      className={`min-w-8 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                        item === page
                          ? 'bg-[#C8102E] text-white'
                          : 'border border-stone-200 bg-white text-stone-700 hover:bg-stone-50'
                      }`}
                    >
                      {item}
                    </button>
                  ),
                )}

                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => goToPage(page + 1)}
                  className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 transition hover:bg-stone-50 disabled:cursor-not-allowed disabled:opacity-45"
                  aria-label="Next page"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </nav>
          )}
        </>
      )}
    </div>
  )
}
