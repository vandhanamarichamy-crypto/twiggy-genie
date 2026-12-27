import { useState } from 'react'
import { AlertTriangle, Clock, Flame, Loader2, Plus, ShieldCheck, Star } from 'lucide-react'
import { useCart } from '../context/CartContext'
import type { Dish } from '../types/api'
import { formatAllergenLabel } from '../utils/allergens'

interface DishCardProps {
  dish: Dish
  restaurantOpen?: boolean
  onAdd?: (dishId: string) => Promise<void>
  canOrder?: boolean
}

export function DishCard({ dish, restaurantOpen = true, onAdd, canOrder = true }: DishCardProps) {
  const { cart } = useCart()
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const cartFromOtherRestaurant = Boolean(
    cart && cart.item_count > 0 && cart.restaurant_id && cart.restaurant_id !== dish.restaurant_id,
  )

  const vegBadge =
    dish.veg_type === 'veg'
      ? { label: dish.jain_friendly ? 'Jain Veg' : 'Veg', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200' }
      : dish.veg_type === 'egg'
        ? { label: 'Egg', cls: 'bg-amber-50 text-amber-700 ring-amber-200' }
        : { label: 'Non-Veg', cls: 'bg-red-50 text-red-700 ring-red-200' }

  const blocked = dish.safety ? !dish.safety.allowed : false

  const handleAdd = async () => {
    if (!onAdd) return
    setAdding(true)
    setError(null)
    try {
      await onAdd(dish.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add dish.')
    } finally {
      setAdding(false)
    }
  }

  return (
    <div
      className={`flex flex-col rounded-2xl border p-4 transition ${
        blocked ? 'border-red-200 bg-red-50/40' : 'border-stone-200 bg-white hover:border-[#F2CBD2] dark:border-[#3F3F48] hover:shadow-sm'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold ring-1 ${vegBadge.cls}`}>
              {vegBadge.label}
            </span>
            <span className="text-[11px] font-medium text-stone-400">{dish.id}</span>
            {dish.safety?.allowed && (
              <span className="inline-flex items-center gap-0.5 text-[11px] font-medium text-emerald-700">
                <ShieldCheck className="h-3 w-3" /> Safe
              </span>
            )}
          </div>
          <h4 className="mt-1.5 font-display text-sm font-bold text-stone-900">{dish.name}</h4>
        </div>

        <div className="text-right">
          <div className="font-display text-base font-extrabold text-stone-900">
            ₹{dish.price.toFixed(0)}
          </div>
          <div className="mt-0.5 flex items-center justify-end gap-0.5 text-xs text-stone-600">
            <Star className="h-3 w-3 fill-amber-400 text-amber-400" />
            {dish.rating.toFixed(1)}
          </div>
        </div>
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-3 text-xs text-stone-500">
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3.5 w-3.5" />
          {dish.prep_minutes}m prep
        </span>
        <span className="inline-flex items-center gap-0.5" title={`Spice level ${dish.spice_level}/5`}>
          {Array.from({ length: 5 }).map((_, idx) => (
            <Flame
              key={idx}
              className={`h-3 w-3 ${idx < dish.spice_level ? 'fill-[#C8102E] text-[#C8102E]' : 'text-stone-200 dark:text-[#42424C]'}`}
            />
          ))}
          <span className="ml-1">{dish.spice_level}/5</span>
        </span>
      </div>

      {/* Allergens */}
      <div className="mt-2.5 flex flex-wrap gap-1">
        {dish.allergens === null ? (
          <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-900">
            <AlertTriangle className="h-3 w-3" /> Allergens unknown (verify)
          </span>
        ) : dish.allergens.length > 0 ? (
          dish.allergens.map((a) => (
            <span
              key={a}
              className="rounded bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-600"
            >
              Contains: {formatAllergenLabel(a)}
            </span>
          ))
        ) : (
          <span className="rounded bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-700">
            No listed allergens
          </span>
        )}
        {cartFromOtherRestaurant && !blocked && (
          <span
            className="rounded bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200"
            title="Dietary check passed, but adding this will ask before replacing your current cart."
          >
            Different restaurant
          </span>
        )}
      </div>

      {blocked && dish.safety && dish.safety.reasons.length > 0 && (
        <p className="mt-2 rounded-lg bg-red-100/80 px-2.5 py-1.5 text-[11px] text-red-800">
          {dish.safety.reasons[0]}
        </p>
      )}

      {error && (
        <p className="mt-2 rounded-lg bg-red-50 px-2.5 py-1.5 text-xs text-red-700 ring-1 ring-red-200">
          {error}
        </p>
      )}

      {canOrder && onAdd && (
        <button
          type="button"
          disabled={adding || !restaurantOpen || blocked}
          onClick={handleAdd}
          className="mt-3 flex items-center justify-center gap-1.5 rounded-xl bg-[#C8102E] dark:bg-[#C8102E] px-3 py-2 text-xs font-semibold text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26] disabled:cursor-not-allowed disabled:bg-stone-200 disabled:text-stone-500"
        >
          {adding ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Adding...
            </>
          ) : !restaurantOpen ? (
            'Restaurant closed'
          ) : blocked ? (
            'Blocked by safety rules'
          ) : (
            <>
              <Plus className="h-3.5 w-3.5" /> Add to cart
            </>
          )}
        </button>
      )}
    </div>
  )
}
