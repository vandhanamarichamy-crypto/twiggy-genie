import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, ApiError } from '../services/api'
import type { CartResponse } from '../types/api'
import { useAuth } from './AuthContext'

interface CartContextValue {
  cart: CartResponse | null
  loading: boolean
  error: string | null
  drawerOpen: boolean
  openDrawer: () => void
  closeDrawer: () => void
  refreshCart: () => Promise<void>
  applyCartSnapshot: (snapshot: CartResponse) => void
  addItem: (dishId: string, quantity?: number) => Promise<CartResponse>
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

  const addItem = useCallback(async (dishId: string, quantity = 1) => {
    setError(null)
    try {
      const updated = await api.addToCart(dishId, quantity)
      setCart(updated)
      return updated
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to add dish.'
      setError(msg)
      throw err
    }
  }, [])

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
        openDrawer: () => setDrawerOpen(true),
        closeDrawer: () => setDrawerOpen(false),
        refreshCart,
        applyCartSnapshot,
        addItem,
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
