import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Loader2, ShieldCheck, ShoppingBag } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { api } from '../services/api'
import { SUPPORTED_CITIES, type OrderPreviewResponse } from '../types/api'

export function CheckoutPage() {
  const { user } = useAuth()
  const { cart, refreshCart } = useCart()
  const navigate = useNavigate()

  const [address, setAddress] = useState(user?.delivery_address || '')
  const [city, setCity] = useState(user?.city || 'Bengaluru')
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null)
  const [extraConfirmChecked, setExtraConfirmChecked] = useState(false)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [placing, setPlacing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handlePreview = async () => {
    setLoadingPreview(true)
    setError(null)
    setExtraConfirmChecked(false)
    try {
      const p = await api.previewOrder({
        delivery_address: address.trim() || null,
        delivery_city: city,
      })
      setPreview(p)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Preview failed.')
    } finally {
      setLoadingPreview(false)
    }
  }

  const handlePlace = async () => {
    if (!preview) return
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
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="font-display text-2xl font-extrabold text-stone-900">Cart &amp; Safe Checkout</h1>
      <p className="mt-1 text-sm text-stone-500">
        Every order requires a backend-verified expiring confirmation ID before placement.
      </p>

      {error && (
        <div className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      <div className="mt-6 grid gap-6 md:grid-cols-2">
        {/* Left: Destination & Items */}
        <div className="space-y-4">
          <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
            <h2 className="font-display text-sm font-bold text-stone-900">Delivery Destination</h2>
            <div className="mt-3 space-y-3">
              <select
                value={city}
                onChange={(e) => {
                  setCity(e.target.value)
                  setPreview(null)
                }}
                className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              <input
                value={address}
                onChange={(e) => {
                  setAddress(e.target.value)
                  setPreview(null)
                }}
                placeholder="Street address, area, landmark"
                className="w-full rounded-xl border border-stone-300 px-3 py-2 text-sm"
              />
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
        <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
          <h2 className="flex items-center gap-2 font-display text-sm font-bold text-stone-900">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            Two-Step Order Confirmation
          </h2>
          <p className="mt-1 text-xs text-stone-500">
            Step 1 revalidates diet, allergens, open status, and locks a SHA-256 cart hash.
          </p>

          <button
            type="button"
            onClick={handlePreview}
            disabled={loadingPreview}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-stone-900 py-2.5 text-sm font-semibold text-white transition hover:bg-stone-800 disabled:bg-stone-400"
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
              <div className="space-y-1 text-stone-700">
                <p>Confirmation ID: <code className="font-mono font-semibold">{preview.confirmation_id}</code></p>
                <p>ETA: ~{preview.eta.eta_minutes} min ({preview.eta.prep_minutes}m prep + {preview.eta.travel_minutes}m travel)</p>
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
                    I explicitly confirm placing this high-value order exceeding <strong>₹2,000</strong> (Total: ₹{preview.total_amount.toFixed(2)}).
                  </span>
                </label>
              )}

              <button
                type="button"
                disabled={placing || (preview.requires_extra_confirmation && !extraConfirmChecked)}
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
