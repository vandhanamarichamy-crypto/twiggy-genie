import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import {
  api,
  ApiError,
  getStoredRefreshToken,
  getStoredToken,
  registerUnauthorizedHandler,
  setStoredRefreshToken,
  setStoredToken,
} from '../services/api'
import type { SignupResponse, TokenResponse, UserProfile } from '../types/api'

interface AuthContextValue {
  user: UserProfile | null
  token: string | null
  loading: boolean
  sessionNotice: string | null
  clearSessionNotice: () => void
  login: (email: string, password: string) => Promise<UserProfile>
  signup: (email: string, password: string, confirmPassword: string) => Promise<SignupResponse>
  verifyEmail: (email: string, otp: string) => Promise<UserProfile>
  applySession: (res: TokenResponse) => void
  logout: () => Promise<void>
  refreshProfile: () => Promise<void>
  setUser: (profile: UserProfile) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(() => getStoredToken())
  const [user, setUser] = useState<UserProfile | null>(null)
  const [loading, setLoading] = useState<boolean>(Boolean(getStoredToken() || getStoredRefreshToken()))
  const [sessionNotice, setSessionNotice] = useState<string | null>(null)

  const clearLocalSession = useCallback(() => {
    setStoredToken(null)
    setStoredRefreshToken(null)
    setToken(null)
    setUser(null)
  }, [])

  const applySession = useCallback((res: TokenResponse) => {
    setStoredToken(res.token)
    if (res.refresh_token) {
      setStoredRefreshToken(res.refresh_token)
    }
    setToken(res.token)
    setUser(res.user)
    setSessionNotice(null)
  }, [])

  const handleUnauthorized = useCallback(() => {
    clearLocalSession()
    setSessionNotice('Your session expired or is no longer valid. Please log in again.')
  }, [clearLocalSession])

  useEffect(() => {
    registerUnauthorizedHandler(handleUnauthorized)
    return () => registerUnauthorizedHandler(null)
  }, [handleUnauthorized])

  const refreshProfile = useCallback(async () => {
    const activeToken = getStoredToken()
    const refreshTok = getStoredRefreshToken()
    if (!activeToken && !refreshTok) {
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
      if (err instanceof ApiError && err.status === 401 && refreshTok) {
        try {
          const renewed = await api.refreshToken(refreshTok)
          applySession(renewed)
        } catch {
          clearLocalSession()
        }
      } else if (err instanceof ApiError && err.status === 401) {
        clearLocalSession()
      }
    } finally {
      setLoading(false)
    }
  }, [applySession, clearLocalSession])

  useEffect(() => {
    refreshProfile()
  }, [refreshProfile])

  const login = useCallback(
    async (email: string, password: string): Promise<UserProfile> => {
      const res = await api.login(email, password)
      applySession(res)
      return res.user
    },
    [applySession],
  )

  const signup = useCallback(
    async (email: string, password: string, confirmPassword: string): Promise<SignupResponse> => {
      // Does NOT authenticate yet — user must verify the 6-digit email OTP first!
      return api.signup({ email, password, confirm_password: confirmPassword })
    },
    [],
  )

  const verifyEmail = useCallback(
    async (email: string, otp: string): Promise<UserProfile> => {
      const res = await api.verifyEmail(email, otp)
      applySession(res)
      return res.user
    },
    [applySession],
  )

  const logout = useCallback(async () => {
    const rt = getStoredRefreshToken()
    try {
      if (getStoredToken()) {
        await api.logout(rt)
      }
    } catch {
      // Clear local session even if token was already expired.
    } finally {
      clearLocalSession()
    }
  }, [clearLocalSession])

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
        verifyEmail,
        applySession,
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
