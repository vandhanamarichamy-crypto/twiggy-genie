import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import {
  api,
  ApiError,
  getStoredToken,
  registerUnauthorizedHandler,
  setStoredToken,
} from '../services/api'
import type { UserProfile } from '../types/api'

interface SignupInput {
  name: string
  email: string
  password: string
  city: string
  delivery_address?: string | null
  diet: string
  allergens: string[]
  default_budget?: number | null
}

interface AuthContextValue {
  user: UserProfile | null
  token: string | null
  loading: boolean
  sessionNotice: string | null
  clearSessionNotice: () => void
  login: (email: string, password: string) => Promise<void>
  signup: (payload: SignupInput) => Promise<void>
  logout: () => Promise<void>
  refreshProfile: () => Promise<void>
  setUser: (profile: UserProfile) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(() => getStoredToken())
  const [user, setUser] = useState<UserProfile | null>(null)
  const [loading, setLoading] = useState<boolean>(Boolean(getStoredToken()))
  const [sessionNotice, setSessionNotice] = useState<string | null>(null)

  const handleUnauthorized = useCallback(() => {
    setStoredToken(null)
    setToken(null)
    setUser(null)
    setSessionNotice('Your session expired or is no longer valid. Please log in again.')
  }, [])

  useEffect(() => {
    registerUnauthorizedHandler(handleUnauthorized)
    return () => registerUnauthorizedHandler(null)
  }, [handleUnauthorized])

  const refreshProfile = useCallback(async () => {
    const activeToken = getStoredToken()
    if (!activeToken) {
      setUser(null)
      setToken(null)
      setLoading(false)
      return
    }
    try {
      const profile = await api.getProfile()
      setUser(profile)
      setToken(activeToken)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setStoredToken(null)
        setToken(null)
        setUser(null)
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refreshProfile()
  }, [refreshProfile])

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login(email, password)
    setStoredToken(res.token)
    setToken(res.token)
    setUser(res.user)
    setSessionNotice(null)
  }, [])

  const signup = useCallback(async (payload: SignupInput) => {
    const res = await api.signup(payload)
    setStoredToken(res.token)
    setToken(res.token)
    setUser(res.user)
    setSessionNotice(null)
  }, [])

  const logout = useCallback(async () => {
    try {
      if (getStoredToken()) {
        await api.logout()
      }
    } catch {
      // Clear local session even if token was already expired.
    } finally {
      setStoredToken(null)
      setToken(null)
      setUser(null)
    }
  }, [])

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        sessionNotice,
        clearSessionNotice: () => setSessionNotice(null),
        login,
        signup,
        logout,
        refreshProfile,
        setUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
