import { Link, useLocation, useParams } from 'react-router-dom'
import { CheckCircle2, ClipboardList, Truck } from 'lucide-react'
import type { OrderResponse } from '../types/api'

export function OrderConfirmPage() {
  const { id } = useParams<{ id: string }>()
  const location = useLocation()
  const order = (location.state as { order?: OrderResponse } | null)?.order

  return (
    <div className="mx-auto max-w-lg px-4 py-16 text-center">
      <div className="rounded-3xl border border-emerald-200 bg-white p-8 shadow-sm">
        <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-100 text-emerald-600">
          <CheckCircle2 className="h-8 w-8" />
        </span>
        <h1 className="mt-4 font-display text-2xl font-extrabold text-stone-900">
          Order Placed!
        </h1>
        <p className="mt-2 text-sm text-stone-600">
          Order <code className="rounded bg-stone-100 px-1.5 py-0.5 font-mono font-semibold">{id}</code> has been confirmed securely.
        </p>
        {order && (
          <div className="mt-4 rounded-xl bg-stone-50 p-4 text-left text-xs text-stone-700">
            <p className="font-semibold text-stone-900">{order.restaurant_name}</p>
            <p className="mt-1">Total: <strong>₹{order.total_amount.toFixed(2)}</strong></p>
            <p className="mt-0.5">Estimated delivery: ~{order.eta_minutes} min</p>
          </div>
        )}
        <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:justify-center">
          <Link
            to={`/orders/${id}`}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#C8102E] dark:bg-[#C8102E] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#A30D26] dark:hover:bg-[#A30D26]"
          >
            <Truck className="h-4 w-4" /> Track Order Live
          </Link>
          <Link
            to="/orders"
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-stone-300 px-5 py-2.5 text-sm font-semibold text-stone-700 hover:bg-stone-50"
          >
            <ClipboardList className="h-4 w-4" /> Order History
          </Link>
        </div>
      </div>
    </div>
  )
}
