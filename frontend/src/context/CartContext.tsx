import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, ApiError } from '../services/api'
import type { CartResponse } from '../types/api'
import { useAuth } from './AuthContext'

export interface PendingCartReplace {
  dishId: string
  dishName: string
  quantity: number
  currentRestaurant: string
  newRestaurant: string
}

interface CartContextValue {
  cart: CartResponse | null
  loading: boolean
  error: string | null
  drawerOpen: boolean
  pendingReplace: PendingCartReplace | null
  replacing: boolean
  replaceError: string | null
  openDrawer: () => void
  closeDrawer: () => void
  refreshCart: () => Promise<void>
  applyCartSnapshot: (snapshot: CartResponse) => void
  addItem: (dishId: string, quantity?: number) => Promise<CartResponse | null>
  confirmReplace: () => Promise<CartResponse | null>
  cancelReplace: () => void
  updateItem: (dishId: string, quantity: number) => Promise<CartResponse>
  removeItem: (dishId: string) => Promise<CartResponse>
  clearAll: () => Promise<CartResponse>
  clearError: () => void
}

const CartContext = createContext<CartContextValue | null>(null)

export function CartProvider({ children }: { children: React.ReactNode }) {
  const { user, token } = useAuth()
  const [cart, setCart] = useState<CartResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [pendingReplace, setPendingReplace] = useState<PendingCartReplace | null>(null)
  const [replacing, setReplacing] = useState(false)
  const [replaceError, setReplaceError] = useState<string | null>(null)

  const refreshCart = useCallback(async () => {
    if (!token) {
      setCart(null)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const fresh = await api.getCart()
      setCart(fresh)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load cart.')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => {
    if (user && token) {
      refreshCart()
    } else {
      setCart(null)
      setError(null)
    }
  }, [user, token, refreshCart])

  const applyCartSnapshot = useCallback((snapshot: CartResponse) => {
    setCart(snapshot)
    setError(null)
  }, [])

  const addItem = useCallback(async (dishId: string, quantity = 1): Promise<CartResponse | null> => {
    setError(null)
    try {
      const updated = await api.addToCart(dishId, quantity, false)
      setCart(updated)
      return updated
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.code === 'RESTAURANT_CONFLICT') {
        const rawDetail =
          err.detail && typeof err.detail === 'object'
            ? (err.detail as { detail?: Record<string, unknown> }).detail
            : undefined
        setReplaceError(null)
        setPendingReplace({
          dishId: String(rawDetail?.dish_id || dishId),
          dishName: String(rawDetail?.dish_name || 'this dish'),
          quantity: Number(rawDetail?.quantity || quantity),
          currentRestaurant: String(rawDetail?.current_restaurant_name || 'another restaurant'),
          newRestaurant: String(rawDetail?.new_restaurant_name || 'this restaurant'),
        })
        return null
      }
      const msg = err instanceof ApiError ? err.message : 'Failed to add dish.'
      setError(msg)
      throw err
    }
  }, [])

  const confirmReplace = useCallback(async (): Promise<CartResponse | null> => {
    if (!pendingReplace) return null
    setReplacing(true)
    setReplaceError(null)
    try {
      // Atomic server-side replace: old cart is preserved if validation fails.
      const updated = await api.addToCart(pendingReplace.dishId, pendingReplace.quantity, true)
      setCart(updated)
      setPendingReplace(null)
      setError(null)
      setDrawerOpen(true)
      return updated
    } catch (err) {
      setReplaceError(err instanceof ApiError ? err.message : 'Could not replace cart.')
      return null
    } finally {
      setReplacing(false)
    }
  }, [pendingReplace])

  const cancelReplace = useCallback(() => {
    if (replacing) return
    setPendingReplace(null)
    setReplaceError(null)
  }, [replacing])

  const updateItem = useCallback(async (dishId: string, quantity: number) => {
    setError(null)
    try {
      const updated = await api.updateCartItem(dishId, quantity)
      setCart(updated)
      return updated
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to update quantity.'
      setError(msg)
      throw err
    }
  }, [])

  const removeItem = useCallback(async (dishId: string) => {
    setError(null)
    try {
      const updated = await api.removeCartItem(dishId)
      setCart(updated)
      return updated
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to remove item.'
      setError(msg)
      throw err
    }
  }, [])

  const clearAll = useCallback(async () => {
    setError(null)
    try {
      const updated = await api.clearCart()
      setCart(updated)
      return updated
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to clear cart.'
      setError(msg)
      throw err
    }
  }, [])

  return (
    <CartContext.Provider
      value={{
        cart,
        loading,
        error,
        drawerOpen,
        pendingReplace,
        replacing,
        replaceError,
        openDrawer: () => setDrawerOpen(true),
        closeDrawer: () => setDrawerOpen(false),
        refreshCart,
        applyCartSnapshot,
        addItem,
        confirmReplace,
        cancelReplace,
        updateItem,
        removeItem,
        clearAll,
        clearError: () => setError(null),
      }}
    >
      {children}
    </CartContext.Provider>
  )
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext)
  if (!ctx) throw new Error('useCart must be used inside CartProvider')
  return ctx
}
