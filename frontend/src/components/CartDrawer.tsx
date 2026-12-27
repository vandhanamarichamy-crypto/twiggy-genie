import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, Loader2, Minus, Plus, ShoppingBag, Trash2, X } from 'lucide-react'
import { useCart } from '../context/CartContext'

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export function CartDrawer() {
  const { cart, loading, error, drawerOpen, closeDrawer, updateItem, removeItem, clearAll } = useCart()
  const dialogRef = useRef<HTMLDivElement | null>(null)
  const closeBtnRef = useRef<HTMLButtonElement | null>(null)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!drawerOpen) return

    // Save focus target so it can be restored when the cart closes (BUG 08).
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    // Move initial focus inside the drawer.
    window.setTimeout(() => {
      closeBtnRef.current?.focus()
    }, 0)

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        closeDrawer()
        return
      }
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        ).filter((el) => el.offsetParent !== null)
        if (focusables.length === 0) {
          e.preventDefault()
          return
        }
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey) {
          if (document.activeElement === first || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault()
            last.focus()
          }
        } else {
          if (document.activeElement === last || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault()
            first.focus()
          }
        }
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = prevOverflow
      previouslyFocusedRef.current?.focus?.()
    }
  }, [drawerOpen, closeDrawer])

  if (!drawerOpen) return null

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-stone-900/40 backdrop-blur-[2px]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) {
          closeDrawer()
        }
      }}
    >
      <div
        ref={dialogRef}
        className="flex h-full w-full max-w-md flex-col bg-white shadow-2xl"
        role="dialog"
        aria-modal="true"
        aria-labelledby="cart-drawer-title"
      >
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-4">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-5 w-5 text-[#C8102E] dark:text-[#FF9AAB]" aria-hidden="true" />
            <h2 id="cart-drawer-title" className="font-display text-lg font-bold text-stone-900">
              Your Cart
            </h2>
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            onClick={closeDrawer}
            className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-[#C8102E]"
            aria-label="Close cart"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          {error && (
            <div role="alert" className="mb-3 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
              {error}
            </div>
          )}

          {loading && !cart ? (
            <div className="flex items-center justify-center py-12 text-sm text-stone-500">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading cart...
            </div>
          ) : !cart || cart.items.length === 0 ? (
            <div className="py-16 text-center">
              <ShoppingBag className="mx-auto h-10 w-10 text-stone-300" aria-hidden="true" />
              <p className="mt-3 font-medium text-stone-700">Your cart is empty</p>
              <p className="mt-1 text-xs text-stone-500">
                Browse restaurants or ask Genie AI to add safe dishes.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between rounded-xl bg-[#FFF1F3] px-3 py-2 text-xs text-[#A30D26] dark:bg-[#242429] dark:text-[#F0F0F3]">
                <span className="font-semibold">{cart.restaurant_name}</span>
                <button
                  type="button"
                  onClick={() => clearAll().catch(() => {})}
                  className="font-medium text-red-600 hover:underline focus:outline-none focus:ring-2 focus:ring-[#C8102E]"
                >
                  Clear all
                </button>
              </div>

              {cart.warnings.length > 0 && (
                <div className="space-y-1 rounded-xl bg-amber-50 p-3 text-xs text-amber-800 ring-1 ring-amber-200">
                  {cart.warnings.map((w, idx) => (
                    <div key={idx} className="flex items-start gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <ul className="divide-y divide-stone-100">
                {cart.items.map((item) => (
                  <li key={item.dish_id} className="flex items-center justify-between gap-3 py-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-stone-900">{item.dish_name}</p>
                      <p className="text-xs text-stone-500">
                        ₹{item.unit_price.toFixed(0)} each • {item.prep_minutes} min prep
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <div className="flex items-center rounded-lg border border-stone-200 bg-stone-50">
                        <button
                          type="button"
                          onClick={() => updateItem(item.dish_id, item.quantity - 1).catch(() => {})}
                          className="p-1.5 text-stone-600 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-[#C8102E]"
                          aria-label={`Decrease ${item.dish_name}`}
                        >
                          <Minus className="h-3.5 w-3.5" />
                        </button>
                        <span className="min-w-6 text-center text-xs font-bold">{item.quantity}</span>
                        <button
                          type="button"
                          onClick={() => updateItem(item.dish_id, item.quantity + 1).catch(() => {})}
                          className="p-1.5 text-stone-600 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-[#C8102E]"
                          aria-label={`Increase ${item.dish_name}`}
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <span className="w-14 text-right text-xs font-bold text-stone-800">
                        ₹{item.line_total.toFixed(0)}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeItem(item.dish_id).catch(() => {})}
                        className="rounded p-1 text-stone-400 hover:text-red-600 focus:outline-none focus:ring-2 focus:ring-[#C8102E]"
                        aria-label={`Remove ${item.dish_name}`}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        {cart && cart.items.length > 0 && (
          <div className="border-t border-stone-200 bg-stone-50 px-5 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
            <div className="space-y-1.5 text-sm">
              <div className="flex justify-between text-stone-600">
                <span>Subtotal</span>
                <span>₹{cart.subtotal.toFixed(2)}</span>
              </div>
              <div className="flex justify-between text-stone-600">
                <span>Delivery fee</span>
                <span>{cart.delivery_fee === 0 ? 'FREE' : `₹${cart.delivery_fee.toFixed(2)}`}</span>
              </div>
              <div className="flex justify-between border-t border-stone-200 pt-2 font-display text-base font-extrabold text-stone-900">
                <span>Total</span>
                <span>₹{cart.total_amount.toFixed(2)}</span>
              </div>
            </div>

            {cart.requires_high_value_confirmation && (
              <p className="mt-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200">
                Total is ₹2,000 or more — extra confirmation required at checkout.
              </p>
            )}

            <Link
              to="/checkout"
              onClick={closeDrawer}
              className="mt-3 block w-full rounded-xl bg-[#C8102E] py-2.5 text-center text-sm font-semibold text-white shadow-sm transition hover:bg-[#A30D26] focus:outline-none focus:ring-2 focus:ring-[#C8102E] focus:ring-offset-2"
            >
              Review &amp; Checkout
            </Link>
          </div>
        )}
      </div>
    </div>
  )
}
