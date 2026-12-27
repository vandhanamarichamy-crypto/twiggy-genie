import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { BotMessageSquare, Loader2, ShieldCheck, Sparkles } from 'lucide-react'
import { DishCard } from '../components/DishCard'
import { RestaurantCard } from '../components/RestaurantCard'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { api } from '../services/api'
import { SUPPORTED_CUISINES, type RecommendationItem, type RestaurantSummary } from '../types/api'
import { formatAllergenList } from '../utils/allergens'

export function HomePage() {
  const { user } = useAuth()
  const { addItem, openDrawer } = useCart()
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([])
  const [recommendations, setRecommendations] = useState<RecommendationItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const profileCacheKey = [
    user?.id || '',
    user?.city || '',
    user?.diet || '',
    user?.is_vegan ? 'vegan' : '',
    [...(user?.allergens || [])].map((a) => a.toLowerCase()).sort().join(','),
    user?.default_budget ?? '',
    [...((user?.food_preferences?.preferred_cuisines as string[] | undefined) || [])]
      .map((c) => c.toLowerCase())
      .sort()
      .join(','),
    [...((user?.food_preferences?.favorite_dishes as string[] | undefined) || [])]
      .map((d) => d.toLowerCase())
      .sort()
      .join(','),
    user?.updated_at || '',
  ].join('|')

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true)
      setError(null)
      try {
        const [restRes, recRes] = await Promise.all([
          api.searchRestaurants({ city: user?.city, is_open: true, limit: 8 }),
          api.getRecommendations({ limit: 4 }),
        ])
        if (!active) return
        setRestaurants(restRes.restaurants)
        setRecommendations(recRes.recommendations)
      } catch (err) {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to load discovery feed.')
      } finally {
        if (active) setLoading(false)
      }
    }
    load()
    return () => {
      active = false
    }
  }, [profileCacheKey, user?.city])

  const handleAdd = async (dishId: string) => {
    const updated = await addItem(dishId, 1)
    if (updated) {
      openDrawer()
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      {/* Personalized welcome banner */}
      <div className="rounded-3xl bg-gradient-to-r from-[#24171B] via-[#A30D26] to-[#C8102E] p-6 text-[#FFFFFF] shadow-md sm:p-8">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-center">
          <div>
            <p className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-[#FFF1F3]">
              <ShieldCheck className="h-3.5 w-3.5" />
              Profile guardrails active: {(user?.is_vegan ? 'VEGAN' : user?.diet || 'veg').toUpperCase()}
              {user?.allergens.length ? ` • No ${formatAllergenList(user.allergens)}` : ''}
            </p>
            <h1 className="mt-3 font-display text-2xl font-extrabold sm:text-3xl">
              Hi {user?.name.split(' ')[0]}, what are you craving in {user?.city}?
            </h1>
            <p className="mt-1 text-sm text-stone-300">
              All recommendations and menus are filtered against your real profile in the backend.
            </p>
          </div>
          <Link
            to="/chat"
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-[#C8102E] px-5 py-3 text-sm font-bold text-white shadow transition hover:bg-[#A30D26] dark:bg-[#C8102E]"
          >
            <BotMessageSquare className="h-4 w-4" />
            Order with Genie AI
          </Link>
        </div>

        {/* Quick cuisine chips */}
        <div className="mt-5 flex flex-wrap gap-2">
          {SUPPORTED_CUISINES.map((c) => (
            <Link
              key={c}
              to={`/search?cuisine=${encodeURIComponent(c)}&city=${encodeURIComponent(user?.city || '')}`}
              className="rounded-full bg-white/10 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-white/25"
            >
              {c}
            </Link>
          ))}
        </div>
      </div>

      {error && (
        <div className="mt-6 rounded-xl bg-red-50 p-4 text-sm text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-20 text-sm text-stone-500">
          <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" />
          Loading open restaurants &amp; safe picks...
        </div>
      ) : (
        <>
          {/* Explainable recommendations */}
          <section className="mt-10">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 font-display text-xl font-extrabold text-[var(--tg-text)]">
                <Sparkles className="h-5 w-5 text-[#C8102E] dark:text-[#FF9AAB]" />
                Safe Picks For You
              </h2>
              <Link to="/chat" className="text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline">
                Ask Genie for more →
              </Link>
            </div>
            {recommendations.length === 0 ? (
              <p className="mt-3 rounded-2xl border border-dashed border-stone-300 bg-white p-6 text-sm text-stone-500">
                No recommendations matched your current city/budget/allergen profile. Try updating your budget in Profile or searching another city.
              </p>
            ) : (
              <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                {recommendations.map((rec) => (
                  <div key={rec.dish.id} className="flex flex-col gap-1.5">
                    <DishCard dish={rec.dish} restaurantOpen={Boolean(rec.dish.restaurant_is_open)} onAdd={handleAdd} />
                    <p className="px-1 text-[11px] leading-snug text-[var(--tg-text-secondary)]">{rec.explanation}</p>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Featured open restaurants */}
          <section className="mt-12">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-xl font-extrabold text-[var(--tg-text)]">
                Open Restaurants in {user?.city}
              </h2>
              <Link to="/search" className="text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline">
                View all &amp; filter →
              </Link>
            </div>
            <div className="mt-4 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
              {restaurants.map((rest) => (
                <RestaurantCard key={rest.id} restaurant={rest} />
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  )
}
