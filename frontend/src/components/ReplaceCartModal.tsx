import { useEffect, useRef } from 'react'
import { AlertTriangle, Loader2 } from 'lucide-react'
import { useCart } from '../context/CartContext'

export function ReplaceCartModal() {
  const { pendingReplace, replacing, replaceError, confirmReplace, cancelReplace } = useCart()
  const keepBtnRef = useRef<HTMLButtonElement | null>(null)
  const replaceBtnRef = useRef<HTMLButtonElement | null>(null)
  const prevFocusedRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!pendingReplace) return
    prevFocusedRef.current = document.activeElement as HTMLElement | null
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.setTimeout(() => keepBtnRef.current?.focus(), 0)

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !replacing) {
        e.preventDefault()
        cancelReplace()
      } else if (e.key === 'Tab') {
        const first = keepBtnRef.current
        const last = replaceBtnRef.current
        if (!first || !last) return
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = prevOverflow
      prevFocusedRef.current?.focus?.()
    }
  }, [pendingReplace, replacing, cancelReplace])

  if (!pendingReplace) return null

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/55 p-4 backdrop-blur-[2px]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !replacing) {
          cancelReplace()
        }
      }}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="replace-cart-title"
        aria-describedby="replace-cart-desc"
        className="w-full max-w-md rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-6 text-[var(--tg-text)] shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">
            <AlertTriangle className="h-5 w-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <h2 id="replace-cart-title" className="font-display text-lg font-extrabold text-[var(--tg-text)]">
              Replace items in your cart?
            </h2>
            <p id="replace-cart-desc" className="mt-2 text-sm leading-relaxed text-[var(--tg-text-secondary)]">
              Your cart contains items from <strong>{pendingReplace.currentRestaurant}</strong>.
              Would you like to clear your cart and add <strong>{pendingReplace.dishName}</strong>{' '}
              from <strong>{pendingReplace.newRestaurant}</strong>?
            </p>
          </div>
        </div>

        {replaceError && (
          <div
            role="alert"
            className="mt-4 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200 dark:bg-red-950/40 dark:text-red-300 dark:ring-red-900/50"
          >
            {replaceError} Your existing cart was preserved.
          </div>
        )}

        <div className="mt-6 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <button
            ref={keepBtnRef}
            type="button"
            disabled={replacing}
            onClick={cancelReplace}
            className="rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-2.5 text-sm font-semibold text-[var(--tg-text)] transition hover:bg-[var(--tg-surface-muted)] disabled:opacity-50"
          >
            Keep Existing Cart
          </button>
          <button
            ref={replaceBtnRef}
            type="button"
            disabled={replacing}
            onClick={() => void confirmReplace()}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#C8102E] px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26] disabled:opacity-60"
          >
            {replacing && <Loader2 className="h-4 w-4 animate-spin" />}
            {replacing ? 'Replacing...' : 'Replace & Add'}
          </button>
        </div>
      </div>
    </div>
  )
}
