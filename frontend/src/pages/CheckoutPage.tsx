import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Loader2, ShieldCheck, ShoppingBag } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { api } from '../services/api'
import { SUPPORTED_CITIES, type OrderPreviewResponse } from '../types/api'
import { formatDeliveryDestination } from '../utils/allergens'

// Must mirror backend city/locality conflict checks for instant inline feedback
// (backend remains the single authoritative source of truth).
const CITY_MENTION_ALIASES: Record<string, string> = {
  bengaluru: 'Bengaluru',
  bangalore: 'Bengaluru',
  indiranagar: 'Bengaluru',
  koramangala: 'Bengaluru',
  whitefield: 'Bengaluru',
  jayanagar: 'Bengaluru',
  'hsr layout': 'Bengaluru',
  'electronic city': 'Bengaluru',
  mumbai: 'Mumbai',
  bombay: 'Mumbai',
  bandra: 'Mumbai',
  andheri: 'Mumbai',
  colaba: 'Mumbai',
  powai: 'Mumbai',
  dadar: 'Mumbai',
  juhu: 'Mumbai',
  delhi: 'Delhi',
  'new delhi': 'Delhi',
  'connaught place': 'Delhi',
  saket: 'Delhi',
  dwarka: 'Delhi',
  'karol bagh': 'Delhi',
  rohini: 'Delhi',
  hyderabad: 'Hyderabad',
  'banjara hills': 'Hyderabad',
  'jubilee hills': 'Hyderabad',
  gachibowli: 'Hyderabad',
  'hitech city': 'Hyderabad',
  secunderabad: 'Hyderabad',
  pune: 'Pune',
  'koregaon park': 'Pune',
  hinjewadi: 'Pune',
  kothrud: 'Pune',
  'viman nagar': 'Pune',
  baner: 'Pune',
  chennai: 'Chennai',
  madras: 'Chennai',
  't nagar': 'Chennai',
  adyar: 'Chennai',
  'anna nagar': 'Chennai',
  velachery: 'Chennai',
  mylapore: 'Chennai',
}

function findConflictingCityInAddress(address: string, selectedCity: string): { term: string; city: string } | null {
  const lower = address.toLowerCase()
  const entries = Object.entries(CITY_MENTION_ALIASES).sort((a, b) => b[0].length - a[0].length)
  for (const [term, mappedCity] of entries) {
    if (mappedCity.toLowerCase() === selectedCity.toLowerCase()) continue
    const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    if (new RegExp(`\\b${escaped}\\b`, 'i').test(lower)) {
      return { term, city: mappedCity }
    }
  }
  return null
}

function formatReadableEta(eta: { eta_minutes: number; prep_minutes: number; travel_minutes: number }): string {
  return `Estimated delivery: ${eta.eta_minutes} minutes (${eta.prep_minutes} min preparation • ${eta.travel_minutes} min travel)`
}

export function CheckoutPage() {
  const { user } = useAuth()
  const { cart, refreshCart } = useCart()
  const navigate = useNavigate()

  const [address, setAddress] = useState(user?.delivery_address || '')
  const [city, setCity] = useState(user?.city || 'Bengaluru')
  const [restaurantCity, setRestaurantCity] = useState<string | null>(null)
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null)
  const [extraConfirmChecked, setExtraConfirmChecked] = useState(false)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [placing, setPlacing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Fetch authoritative restaurant city so we can show serviceability feedback immediately.
  useEffect(() => {
    const restId = cart?.restaurant_id
    if (!restId) {
      setRestaurantCity(null)
      return
    }
    const controller = new AbortController()
    api
      .getRestaurant(restId, { signal: controller.signal })
      .then((rest) => setRestaurantCity(rest.city))
      .catch(() => {
        // Ignore transient fetch errors; backend revalidates authoritatively on preview/place.
      })
    return () => controller.abort()
  }, [cart?.restaurant_id])

  // Invalidate any stale preview when cart items, quantities, totals, or destination change.
  const cartFingerprint = cart
    ? `${cart.restaurant_id}|${cart.total_amount}|${cart.items.map((i) => `${i.dish_id}:${i.quantity}`).join(',')}`
    : ''
  useEffect(() => {
    setPreview(null)
    setExtraConfirmChecked(false)
  }, [cartFingerprint, address, city])

  const destinationValidation = useMemo(() => {
    const trimmed = address.trim()
    const alnumCount = (trimmed.match(/[a-zA-Z0-9]/g) || []).length
    let addressError: string | null = null
    let cityError: string | null = null
    let conflict: { term: string; city: string } | null = null

    if (!city.trim()) {
      cityError = 'Please select a delivery city.'
    } else if (restaurantCity && restaurantCity.toLowerCase() !== city.toLowerCase()) {
      cityError = `Intercity delivery is not supported. ${cart?.restaurant_name || 'This restaurant'} is in ${restaurantCity}, not ${city}.`
    }

    if (!trimmed) {
      addressError = 'Delivery address is required. Enter a street address, area, or landmark.'
    } else if (trimmed.length < 5 || alnumCount < 4) {
      addressError = 'Delivery address is too short or incomplete. Include at least a street or area name.'
    } else if (city.trim()) {
      conflict = findConflictingCityInAddress(trimmed, city)
      if (conflict) {
        addressError = `Address mentions "${conflict.term}" (${conflict.city}), which conflicts with your selected city (${city}).`
      }
    }

    return {
      valid: !addressError && !cityError,
      addressError,
      cityError,
      conflict,
    }
  }, [address, city, restaurantCity, cart?.restaurant_name])

  const handleCityChange = (nextCity: string) => {
    setCity(nextCity)
    setError(null)
    setPreview(null)
    // Prompt/warn user immediately if current address clearly belongs to another city.
    if (address.trim()) {
      const conflict = findConflictingCityInAddress(address.trim(), nextCity)
      if (conflict) {
        setError(
          `Your current address appears to be in ${conflict.city}, which conflicts with ${nextCity}. Please clear or update it before verifying your order.`,
        )
      }
    }
  }

  const handlePreview = async () => {
    if (!destinationValidation.valid) {
      setError(destinationValidation.cityError || destinationValidation.addressError)
      return
    }
    setLoadingPreview(true)
    setError(null)
    setExtraConfirmChecked(false)
    try {
      const p = await api.previewOrder({
        delivery_address: address.trim(),
        delivery_city: city,
      })
      setPreview(p)
    } catch (err) {
      setPreview(null)
      setError(err instanceof Error ? err.message : 'Preview failed.')
    } finally {
      setLoadingPreview(false)
    }
  }

  const handlePlace = async () => {
    if (!preview || !destinationValidation.valid) return
    setPlacing(true)
    setError(null)
    try {
      const order = await api.placeOrder(
        preview.confirmation_id,
        preview.requires_extra_confirmation ? extraConfirmChecked : false,
      )
      await refreshCart()
      navigate(`/orders/confirmed/${order.id}`, { state: { order }, replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Order placement rejected.')
    } finally {
      setPlacing(false)
    }
  }

  if (!cart || cart.items.length === 0) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16 text-center">
        <ShoppingBag className="mx-auto h-10 w-10 text-stone-300" />
        <h1 className="mt-3 font-display text-2xl font-bold text-stone-900">Your cart is empty</h1>
        <p className="mt-1 text-sm text-stone-500">Add safe dishes before checking out.</p>
        <Link
          to="/search"
          className="mt-5 inline-block rounded-xl bg-[#C8102E] dark:bg-[#C8102E] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#A30D26] dark:hover:bg-[#A30D26]"
        >
          Browse Restaurants
        </Link>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-3xl overflow-x-clip px-4 pt-8 pb-[max(2rem,env(safe-area-inset-bottom))]">
      <h1 className="font-display text-2xl font-extrabold text-stone-900">Cart &amp; Safe Checkout</h1>
      <p className="mt-1 text-sm text-stone-500">
        Every order requires a validated destination and expiring confirmation ID before placement.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200"
        >
          {error}
        </div>
      )}

      <div className="mt-6 grid gap-6 md:grid-cols-2">
        {/* Left: Destination & Items */}
        <div className="min-w-0 space-y-4">
          <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
            <h2 className="font-display text-sm font-bold text-stone-900">Delivery Destination</h2>
            {restaurantCity && (
              <p className="mt-1 text-xs text-stone-500">
                Delivering from <strong>{cart.restaurant_name}</strong> ({restaurantCity} only)
              </p>
            )}
            <div className="mt-3 space-y-3">
              <div>
                <label htmlFor="checkout-city" className="mb-1 block text-xs font-semibold text-stone-700">
                  Delivery city
                </label>
                <select
                  id="checkout-city"
                  value={city}
                  onChange={(e) => handleCityChange(e.target.value)}
                  aria-invalid={Boolean(destinationValidation.cityError)}
                  aria-describedby={destinationValidation.cityError ? 'checkout-city-error' : undefined}
                  className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
                >
                  {SUPPORTED_CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                {destinationValidation.cityError && (
                  <div id="checkout-city-error" className="mt-1.5 flex items-start justify-between gap-2 text-xs text-red-700">
                    <span>{destinationValidation.cityError}</span>
                    {restaurantCity && (
                      <button
                        type="button"
                        onClick={() => handleCityChange(restaurantCity)}
                        className="shrink-0 font-semibold text-[#C8102E] underline dark:text-[#FF9AAB]"
                      >
                        Switch to {restaurantCity}
                      </button>
                    )}
                  </div>
                )}
              </div>

              <div>
                <label htmlFor="checkout-address" className="mb-1 block text-xs font-semibold text-stone-700">
                  Delivery address
                </label>
                <input
                  id="checkout-address"
                  value={address}
                  onChange={(e) => {
                    setAddress(e.target.value)
                    setError(null)
                  }}
                  placeholder="Street address, area, landmark"
                  aria-invalid={Boolean(destinationValidation.addressError)}
                  aria-describedby={destinationValidation.addressError ? 'checkout-address-error' : undefined}
                  className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm focus:border-[#C8102E] focus:outline-none focus:ring-2 focus:ring-[#FFF1F3]"
                />
                {destinationValidation.addressError && (
                  <div id="checkout-address-error" className="mt-1.5 flex items-start justify-between gap-2 text-xs text-red-700">
                    <span>{destinationValidation.addressError}</span>
                    {destinationValidation.conflict && (
                      <button
                        type="button"
                        onClick={() => setAddress('')}
                        className="shrink-0 font-semibold text-[#C8102E] underline dark:text-[#FF9AAB]"
                      >
                        Clear address
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
            <h2 className="font-display text-sm font-bold text-stone-900">{cart.restaurant_name}</h2>
            <ul className="mt-3 space-y-2 text-xs">
              {cart.items.map((item) => (
                <li key={item.dish_id} className="flex justify-between text-stone-700">
                  <span>{item.quantity}x {item.dish_name}</span>
                  <span className="font-semibold">₹{item.line_total.toFixed(2)}</span>
                </li>
              ))}
            </ul>
            <div className="mt-3 space-y-1 border-t border-stone-100 pt-3 text-sm">
              <div className="flex justify-between text-stone-600">
                <span>Subtotal</span>
                <span>₹{cart.subtotal.toFixed(2)}</span>
              </div>
              <div className="flex justify-between text-stone-600">
                <span>Delivery</span>
                <span>{cart.delivery_fee === 0 ? 'FREE' : `₹${cart.delivery_fee.toFixed(2)}`}</span>
              </div>
              <div className="flex justify-between font-display text-base font-extrabold text-stone-900">
                <span>Total</span>
                <span>₹{cart.total_amount.toFixed(2)}</span>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Confirmation step */}
        <div className="min-w-0 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
          <h2 className="flex items-center gap-2 font-display text-sm font-bold text-stone-900">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            Two-Step Order Confirmation
          </h2>
          <p className="mt-1 text-xs text-stone-500">
            Step 1 verifies food safety, delivery serviceability, and locks your cart &amp; address before placement.
          </p>

          <button
            type="button"
            onClick={handlePreview}
            disabled={loadingPreview || !destinationValidation.valid}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-stone-900 py-2.5 text-sm font-semibold text-white transition hover:bg-stone-800 disabled:cursor-not-allowed disabled:bg-stone-400"
          >
            {loadingPreview && <Loader2 className="h-4 w-4 animate-spin" />}
            {preview ? 'Refresh Order Preview' : 'Preview & Verify Order'}
          </button>

          {preview && (
            <div className="mt-4 space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-emerald-800">
                <CheckCircle2 className="h-4 w-4" />
                Order Verified &amp; Ready
              </div>
              <div className="space-y-1 text-stone-700 break-words">
                <p>Confirmation ID: <code className="break-all font-mono font-semibold">{preview.confirmation_id}</code></p>
                <p>{formatReadableEta(preview.eta)}</p>
                <p>Deliver to: {formatDeliveryDestination(preview.delivery_address, preview.delivery_city)}</p>
                <p>Expires: {new Date(preview.expires_at).toLocaleTimeString()}</p>
              </div>

              {preview.requires_extra_confirmation && (
                <label className="flex items-start gap-2 rounded-lg bg-amber-50 p-2.5 text-amber-900 ring-1 ring-amber-200">
                  <input
                    type="checkbox"
                    checked={extraConfirmChecked}
                    onChange={(e) => setExtraConfirmChecked(e.target.checked)}
                    className="mt-0.5 accent-amber-600"
                  />
                  <span>
                    <AlertTriangle className="mr-1 inline h-3.5 w-3.5" />
                    I explicitly confirm placing this high-value order of <strong>₹2,000 or more</strong> (Total: ₹{preview.total_amount.toFixed(2)}).
                  </span>
                </label>
              )}

              <button
                type="button"
                disabled={placing || !destinationValidation.valid || (preview.requires_extra_confirmation && !extraConfirmChecked)}
                onClick={handlePlace}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] dark:bg-[#C8102E] py-2.5 text-sm font-bold text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26] disabled:cursor-not-allowed disabled:bg-stone-300"
              >
                {placing && <Loader2 className="h-4 w-4 animate-spin" />}
                Confirm &amp; Place Order (₹{preview.total_amount.toFixed(2)})
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
