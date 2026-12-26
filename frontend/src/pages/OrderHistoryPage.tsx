import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, ClipboardList, Loader2 } from 'lucide-react'
import { api } from '../services/api'
import type { OrderResponse } from '../types/api'

const STATUS_BADGE: Record<string, string> = {
  PLACED: 'bg-sky-50 text-sky-700 ring-sky-200',
  ACCEPTED: 'bg-[#FFF1F3] dark:bg-[#242429] text-[#C8102E] dark:text-[#F0F0F3] ring-[#F2CBD2] dark:ring-[#3F3F48]',
  PREPARING: 'bg-amber-50 text-amber-800 ring-amber-200',
  OUT_FOR_DELIVERY: 'bg-[#FFF1F3] dark:bg-[#242429] text-[#C8102E] dark:text-[#F0F0F3] ring-[#F2CBD2] dark:ring-[#3F3F48]',
  DELIVERED: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  CANCELLED: 'bg-red-50 text-red-700 ring-red-200',
}

export function OrderHistoryPage() {
  const [orders, setOrders] = useState<OrderResponse[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true)
      try {
        const res = await api.listOrders()
        if (!active) return
        setOrders(res.orders)
      } catch (err) {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to load orders.')
      } finally {
        if (active) setLoading(false)
      }
    }
    load()
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <h1 className="font-display text-2xl font-extrabold text-stone-900">Your Orders</h1>
      <p className="mt-1 text-sm text-stone-500">Strictly isolated to your authenticated account.</p>

      {error && (
        <div className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
          {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16 text-sm text-stone-500">
          <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" /> Loading orders...
        </div>
      ) : orders.length === 0 ? (
        <div className="mt-8 rounded-2xl border border-dashed border-stone-300 bg-white py-16 text-center">
          <ClipboardList className="mx-auto h-9 w-9 text-stone-300" />
          <p className="mt-3 font-medium text-stone-700">No orders yet</p>
          <Link to="/chat" className="mt-2 inline-block text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline">
            Ask Genie AI to help you order →
          </Link>
        </div>
      ) : (
        <ul className="mt-6 space-y-3">
          {orders.map((order) => (
            <li key={order.id}>
              <Link
                to={`/orders/${order.id}`}
                className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-[#D8CCD0] dark:border-[#3F3F48] hover:shadow-md"
              >
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-display text-sm font-bold text-stone-900">
                      {order.restaurant_name}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${
                        STATUS_BADGE[order.status] || 'bg-stone-100 text-stone-700 ring-stone-200'
                      }`}
                    >
                      {order.status.replace(/_/g, ' ')}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-stone-500">
                    {order.id} • {order.items.length} dish(es) • {new Date(order.placed_at).toLocaleString()}
                  </p>
                </div>

                <div className="flex items-center gap-3">
                  <span className="font-display text-base font-extrabold text-stone-900">
                    ₹{order.total_amount.toFixed(2)}
                  </span>
                  <ArrowRight className="h-4 w-4 text-[#C8102E]" />
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
