import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, Loader2, LogIn, MailCheck } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { ApiError } from '../services/api'

export function LoginPage() {
  const { login, sessionNotice, clearSessionNotice } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const locState = (location.state as { from?: string; resetSuccess?: boolean } | null) || null
  const redirectTo = locState?.from || '/home'

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [needsVerify, setNeedsVerify] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    setNeedsVerify(false)
    clearSessionNotice()
    try {
      const loggedInUser = await login(email.trim().toLowerCase(), password)
      if (loggedInUser.onboarding_completed === false) {
        navigate('/onboarding', { replace: true })
      } else {
        navigate(redirectTo, { replace: true })
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'EMAIL_NOT_VERIFIED') {
        setNeedsVerify(true)
      }
      setError(err instanceof Error ? err.message : 'Login failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-[75vh] max-w-md items-center px-4 py-12">
      <div className="w-full rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-8 shadow-sm">
        <div className="text-center">
          <h1 className="font-display text-2xl font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
            Welcome back
          </h1>
          <p className="mt-1 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
            Log in to continue ordering with Twiggy Genie.
          </p>
        </div>

        {locState?.resetSuccess && (
          <div className="mt-4 rounded-xl bg-emerald-50 p-3 text-xs font-medium text-emerald-800 ring-1 ring-emerald-200">
            Your password has been updated. Please log in with your new password.
          </div>
        )}

        {sessionNotice && (
          <div className="mt-4 flex items-start gap-2 rounded-xl bg-amber-50 p-3 text-xs text-amber-900 ring-1 ring-amber-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{sessionNotice}</span>
          </div>
        )}

        {error && (
          <div className="mt-4 space-y-2 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
            {needsVerify && email.trim() && (
              <Link
                to={`/verify-email?email=${encodeURIComponent(email.trim().toLowerCase())}`}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#C8102E] px-3 py-1.5 font-semibold text-white hover:bg-[#A30D26]"
              >
                <MailCheck className="h-3.5 w-3.5" /> Verify Email / Resend Code
              </Link>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label
              htmlFor="login-email"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Email address
            </label>
            <input
              id="login-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <div className="flex items-center justify-between">
              <label
                htmlFor="login-password"
                className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
              >
                Password
              </label>
              <Link
                to="/forgot-password"
                className="text-xs font-semibold text-[#C8102E] hover:underline dark:text-[#F0F0F3]"
              >
                Forgot password?
              </Link>
            </div>
            <input
              id="login-password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
              placeholder="••••••••"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <LogIn className="h-4 w-4" />}
            {submitting ? 'Logging in...' : 'Log in'}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-[#5A464C] dark:text-[#C4C4CC]">
          New to Twiggy Genie?{' '}
          <Link to="/signup" className="font-bold text-[#C8102E] hover:underline dark:text-[#F0F0F3]">
            Create an account
          </Link>
        </p>
      </div>
    </div>
  )
}
