import { Check, XCircle } from 'lucide-react'
import type { OrderStatus } from '../types/api'

const LIFECYCLE_STEPS: { status: OrderStatus; label: string }[] = [
  { status: 'PLACED', label: 'Placed' },
  { status: 'ACCEPTED', label: 'Accepted' },
  { status: 'PREPARING', label: 'Preparing' },
  { status: 'OUT_FOR_DELIVERY', label: 'Out for Delivery' },
  { status: 'DELIVERED', label: 'Delivered' },
]

export function OrderTrackerBar({ status }: { status: OrderStatus }) {
  if (status === 'CANCELLED') {
    return (
      <div className="flex items-center gap-2 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm font-semibold text-red-800">
        <XCircle className="h-5 w-5 text-red-600" />
        This order has been cancelled.
      </div>
    )
  }

  const currentIdx = LIFECYCLE_STEPS.findIndex((s) => s.status === status)

  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-5">
      <div className="grid grid-cols-5 gap-2">
        {LIFECYCLE_STEPS.map((step, idx) => {
          const completed = idx < currentIdx
          const current = idx === currentIdx
          return (
            <div key={step.status} className="flex flex-col items-center text-center">
              <div
                className={`flex h-9 w-9 items-center justify-center rounded-full text-xs font-bold transition ${
                  completed
                    ? 'bg-emerald-600 text-white'
                    : current
                      ? 'bg-[#C8102E] dark:bg-[#C8102E] text-white ring-4 ring-[#FFF1F3] dark:ring-[#4F252E]'
                      : 'bg-stone-100 text-stone-400'
                }`}
              >
                {completed ? <Check className="h-4 w-4" /> : idx + 1}
              </div>
              <span
                className={`mt-2 text-[11px] font-semibold sm:text-xs ${
                  current ? 'text-[#C8102E] dark:text-[#F0F0F3]' : completed ? 'text-emerald-700' : 'text-stone-400'
                }`}
              >
                {step.label}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}
