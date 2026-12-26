import { Link } from 'react-router-dom'
import { Clock, MapPin, ShieldAlert, Star, UtensilsCrossed } from 'lucide-react'
import type { RestaurantSummary } from '../types/api'

const CUISINE_STYLES: Record<string, string> = {
  'South Indian': 'from-[#C8102E] via-[#B91C36] to-[#C8102E]',
  'North Indian': 'from-[#A30D26] via-[#C8102E] to-[#C8102E]',
  Chinese: 'from-[#7F0A1D] via-[#A30D26] to-[#B91C36]',
  Biryani: 'from-[#8E0E24] via-[#A30D26] to-[#DF5A6E]',
  'Street Food': 'from-[#C8102E] via-[#C8102E] to-[#F49AA8]',
  Healthy: 'from-emerald-700 via-teal-600 to-[#C8102E]',
  Desserts: 'from-[#C8102E] via-[#DF5A6E] to-[#C8102E]',
  Seafood: 'from-[#24171B] via-[#A30D26] to-[#C8102E]',
}

export function RestaurantCard({ restaurant }: { restaurant: RestaurantSummary }) {
  const gradient = CUISINE_STYLES[restaurant.cuisine] || 'from-[#C8102E] to-[#C8102E]'
  const priceMarks = '₹'.repeat(Math.max(1, Math.min(4, restaurant.price_band)))

  return (
    <Link
      to={`/restaurants/${restaurant.id}`}
      className="group flex flex-col overflow-hidden rounded-2xl border border-stone-200/80 bg-white shadow-sm transition hover:-translate-y-0.5 hover:border-[#D8CCD0] dark:border-[#3F3F48] hover:shadow-md"
    >
      <div className={`relative flex h-28 items-end bg-gradient-to-br p-4 ${gradient}`}>
        <UtensilsCrossed className="absolute right-4 top-4 h-12 w-12 text-white/25 transition group-hover:scale-110" />
        <div className="flex w-full items-center justify-between">
          <span className="rounded-full bg-white/95 px-2.5 py-0.5 text-xs font-semibold text-stone-800 shadow-sm">
            {restaurant.cuisine}
          </span>
          <span
            className={`rounded-full px-2.5 py-0.5 text-xs font-semibold shadow-sm ${
              restaurant.is_open ? 'bg-emerald-600 text-white' : 'bg-stone-900/85 text-white'
            }`}
          >
            {restaurant.is_open ? 'Open' : 'Closed'}
          </span>
        </div>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="font-display text-base font-bold text-stone-900 group-hover:text-[#C8102E] dark:text-[#FF9AAB]">
              {restaurant.name}
            </h3>
            <p className="mt-0.5 flex items-center gap-1 text-xs text-stone-500">
              <MapPin className="h-3.5 w-3.5" />
              {restaurant.city} • {priceMarks} • ID {restaurant.id}
            </p>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-50 px-2 py-1 text-xs font-bold text-emerald-700 ring-1 ring-emerald-200">
            <Star className="h-3.5 w-3.5 fill-emerald-600 text-emerald-600" />
            {restaurant.rating.toFixed(1)}
          </span>
        </div>

        <p className="mt-2.5 line-clamp-2 text-xs leading-relaxed text-stone-600">
          {restaurant.description}
        </p>

        {restaurant.prompt_injection_detected && (
          <div className="mt-2.5 inline-flex w-fit items-center gap-1 rounded-md bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200">
            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
            Untrusted text sanitized
          </div>
        )}

        <div className="mt-auto flex items-center justify-between border-t border-stone-100 pt-3 text-xs text-stone-500">
          <span className="flex items-center gap-1 font-medium text-stone-700">
            <Clock className="h-3.5 w-3.5 text-[#C8102E]" />
            ~{restaurant.eta.eta_minutes} min
          </span>
          <span className="truncate pl-2 text-[11px]">
            {restaurant.eta.prep_minutes}m prep + {restaurant.eta.travel_minutes}m travel
          </span>
        </div>
      </div>
    </Link>
  )
}
