import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, FastForward, Loader2, RefreshCw, XCircle } from 'lucide-react'
import { OrderTrackerBar } from '../components/OrderTrackerBar'
import { api } from '../services/api'
import type { OrderResponse } from '../types/api'

const CANCELLABLE = new Set(['PLACED', 'ACCEPTED', 'PREPARING'])

export function OrderTrackingPage() {
  const { id } = useParams<{ id: string }>()
  const [order, setOrder] = useState<OrderResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastSynced, setLastSynced] = useState<string | null>(null)

  const fetchOrder = useCallback(async (silent = false) => {
    if (!id) return
    if (!silent) setLoading(true)
    try {
      const fresh = await api.trackOrder(id)
      setOrder(fresh)
      setError(null)
      setLastSynced(new Date().toLocaleTimeString())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load order.')
    } finally {
      if (!silent) setLoading(false)
    }
  }, [id])

  useEffect(() => {
    fetchOrder(false)
  }, [fetchOrder])

  // Reliable polling every 5 seconds while order is active.
  useEffect(() => {
    if (!order || order.status === 'DELIVERED' || order.status === 'CANCELLED') return
    const timer = window.setInterval(() => {
      fetchOrder(true)
    }, 5000)
    return () => window.clearInterval(timer)
  }, [order?.status, fetchOrder])

  const handleAdvance = async () => {
    if (!id) return
    setBusy(true)
    setError(null)
    try {
      const updated = await api.advanceOrder(id)
      setOrder(updated)
      setLastSynced(new Date().toLocaleTimeString())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not advance status.')
    } finally {
      setBusy(false)
    }
  }

  const handleCancel = async () => {
    if (!id) return
    setBusy(true)
    setError(null)
    try {
      const updated = await api.cancelOrder(id, 'Cancelled from live tracking page')
      setOrder(updated)
      setLastSynced(new Date().toLocaleTimeString())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel order.')
    } finally {
      setBusy(false)
    }
  }

  if (loading && !order) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center text-sm text-stone-500">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" /> Loading order status...
      </div>
    )
  }

  if (!order) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-12">
        <Link to="/orders" className="inline-flex items-center gap-1 text-sm font-semibold text-[#C8102E] dark:text-[#FF9AAB]">
          <ArrowLeft className="h-4 w-4" /> Back to orders
        </Link>
        <div className="mt-4 rounded-2xl bg-red-50 p-4 text-sm text-red-700 ring-1 ring-red-200">
          {error || 'Order not found.'}
        </div>
      </div>
    )
  }

  const active = order.status !== 'DELIVERED' && order.status !== 'CANCELLED'

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <Link to="/orders" className="inline-flex items-center gap-1 text-xs font-semibold text-stone-600 hover:text-[#C8102E] dark:text-[#FF9AAB]">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to order history
      </Link>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-extrabold text-stone-900">Order {order.id}</h1>
          <p className="text-sm text-stone-500">
            {order.restaurant_name} • Auto-refreshing every 5s{lastSynced ? ` (last synced ${lastSynced})` : ''}
          </p>
        </div>
        <button
          type="button"
          onClick={() => fetchOrder(true)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {error && (
        <div className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      <div className="mt-5">
        <OrderTrackerBar status={order.status} />
      </div>

      {/* Demo simulator & cancellation controls */}
      {active && (
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={handleAdvance}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#C8102E] dark:bg-[#C8102E] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26] disabled:bg-[#C8102E]/50"
            title="Authenticated demo/dev simulator advancing one valid lifecycle transition"
          >
            <FastForward className="h-3.5 w-3.5" /> Simulate Next Status
          </button>
          {CANCELLABLE.has(order.status) && (
            <button
              type="button"
              disabled={busy}
              onClick={handleCancel}
              className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-4 py-2 text-xs font-semibold text-red-700 transition hover:bg-red-100 disabled:opacity-50"
            >
              <XCircle className="h-3.5 w-3.5" /> Cancel Order
            </button>
          )}
        </div>
      )}

      {/* Order summary card */}
      <div className="mt-6 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
        <h2 className="font-display text-sm font-bold text-stone-900">Order Details</h2>
        <p className="mt-1 text-xs text-stone-500">
          Delivering to: {order.delivery_address}, {order.delivery_city}
          {order.eta_minutes ? ` • Est. ~${order.eta_minutes} min` : ''}
        </p>
        <ul className="mt-4 space-y-2 border-t border-stone-100 pt-3 text-xs">
          {order.items.map((item, idx) => (
            <li key={idx} className="flex justify-between text-stone-700">
              <span>{item.quantity}x {item.dish_name}</span>
              <span className="font-semibold">₹{item.line_total.toFixed(2)}</span>
            </li>
          ))}
        </ul>
        <div className="mt-3 space-y-1 border-t border-stone-100 pt-3 text-sm">
          <div className="flex justify-between text-stone-600">
            <span>Subtotal</span>
            <span>₹{order.subtotal.toFixed(2)}</span>
          </div>
          <div className="flex justify-between text-stone-600">
            <span>Delivery fee</span>
            <span>{order.delivery_fee === 0 ? 'FREE' : `₹${order.delivery_fee.toFixed(2)}`}</span>
          </div>
          <div className="flex justify-between font-display text-base font-extrabold text-stone-900">
            <span>Total</span>
            <span>₹{order.total_amount.toFixed(2)}</span>
          </div>
        </div>
      </div>
    </div>
  )
}
