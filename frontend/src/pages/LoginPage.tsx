import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { AlertCircle, Loader2, LogIn, RefreshCw, Sparkles } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { api, ApiError } from '../services/api'

// Public competition judge demo credentials (normal user role, no admin privileges).
export const PUBLIC_DEMO_EMAIL = 'demo@twiggygenie.app'
export const PUBLIC_DEMO_PASSWORD = 'TwiggyDemo@2026'

export function LoginPage() {
  const { login, sessionNotice, clearSessionNotice } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const locState = (location.state as { from?: string } | null) || null
  const redirectTo = locState?.from && locState.from !== '/' && locState.from !== '/login' && locState.from !== '/signup'
    ? locState.from
    : '/discover'
  const isDemoPrefill = searchParams.get('demo') === '1'

  const [email, setEmail] = useState(isDemoPrefill ? PUBLIC_DEMO_EMAIL : '')
  const [password, setPassword] = useState(isDemoPrefill ? PUBLIC_DEMO_PASSWORD : '')
  const [submitting, setSubmitting] = useState(false)
  const [wakingMessage, setWakingMessage] = useState<string | null>(null)
  const [lastAttempt, setLastAttempt] = useState<{ email: string; password: string } | null>(null)
  const submittingRef = useRef(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (isDemoPrefill) {
      setEmail(PUBLIC_DEMO_EMAIL)
      setPassword(PUBLIC_DEMO_PASSWORD)
    }
  }, [isDemoPrefill])

  const submitCredentials = async (targetEmail: string, targetPassword: string) => {
    if (submittingRef.current) return
    submittingRef.current = true
    setSubmitting(true)
    setError(null)
    setWakingMessage(null)
    setLastAttempt({ email: targetEmail, password: targetPassword })
    clearSessionNotice()
    try {
      const loggedInUser = await login(targetEmail.trim().toLowerCase(), targetPassword)
      if (loggedInUser.onboarding_completed === false) {
        navigate('/onboarding', { replace: true })
      } else {
        navigate(redirectTo, { replace: true })
      }
    } catch (err) {
      const isColdStart =
        err instanceof ApiError && (err.status === 0 || err.status === 408 || err.status === 502 || err.status === 503 || err.status === 504)
      if (isColdStart) {
        setWakingMessage('Server is waking up — waiting for Twiggy Genie backend to become ready…')
        const ready = await api.waitForHealth({
          maxWaitMs: 60000,
          onAttempt: (_attempt, elapsedMs) => {
            const secs = Math.max(1, Math.round(elapsedMs / 1000))
            setWakingMessage(`Starting up Twiggy Genie server… (${secs}s elapsed, free-tier cold starts can take up to 60s)`)
          },
        })
        if (ready) {
          setWakingMessage('Backend is ready — completing sign-in…')
          try {
            const loggedInUser = await login(targetEmail.trim().toLowerCase(), targetPassword)
            setWakingMessage(null)
            if (loggedInUser.onboarding_completed === false) {
              navigate('/onboarding', { replace: true })
            } else {
              navigate(redirectTo, { replace: true })
            }
            return
          } catch (retryErr) {
            setWakingMessage(null)
            setError(retryErr instanceof Error ? retryErr.message : 'Login failed after server woke up.')
          }
        } else {
          setWakingMessage(null)
          setError('Server is still starting up. Please tap Retry in a few seconds.')
        }
      } else {
        setError(err instanceof Error ? err.message : 'Login failed.')
      }
    } finally {
      setWakingMessage(null)
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    await submitCredentials(email, password)
  }

  const handleDemoLogin = async () => {
    setEmail(PUBLIC_DEMO_EMAIL)
    setPassword(PUBLIC_DEMO_PASSWORD)
    await submitCredentials(PUBLIC_DEMO_EMAIL, PUBLIC_DEMO_PASSWORD)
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

        {isDemoPrefill && (
          <div className="mt-4 flex items-start gap-2 rounded-xl bg-[#FFF1F3] p-3 text-xs text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#2C171C] dark:text-[#FF9AAB] dark:ring-[#4F252E]">
            <Sparkles className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              <strong>Public Judge Demo credentials prefilled.</strong> Click{' '}
              <strong>Log in</strong> below to explore Twiggy Genie with a normal isolated demo
              account.
            </span>
          </div>
        )}

        {sessionNotice && (
          <div className="mt-4 flex items-start gap-2 rounded-xl bg-amber-50 p-3 text-xs text-amber-900 ring-1 ring-amber-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{sessionNotice}</span>
          </div>
        )}

        {wakingMessage && (
          <div className="mt-4 flex items-start gap-2 rounded-xl bg-[#FFF1F3] p-3 text-xs text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#2C171C] dark:text-[#FF9AAB] dark:ring-[#4F252E]">
            <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin" />
            <span>{wakingMessage}</span>
          </div>
        )}

        {error && (
          <div className="mt-4 flex flex-col gap-2 rounded-xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
            {lastAttempt && !submitting && (
              <button
                type="button"
                onClick={() => void submitCredentials(lastAttempt.email, lastAttempt.password)}
                className="inline-flex w-fit items-center gap-1 rounded-lg bg-red-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-red-700"
              >
                <RefreshCw className="h-3 w-3" /> Retry Login
              </button>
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
            <label
              htmlFor="login-password"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Password
            </label>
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

        <section
          aria-labelledby="judge-demo-heading"
          className="mt-6 rounded-2xl border border-[#F2CBD2] bg-[#FFF1F3]/75 p-4 dark:border-[#4F252E] dark:bg-[#22161A]"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2
                id="judge-demo-heading"
                className="font-display text-sm font-extrabold text-[#24171B] dark:text-[#F4F4F5]"
              >
                Judge Demo Account
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                Public judge/demo account using the normal login flow (isolated standard user, no
                admin privileges).
              </p>
            </div>
            <span className="shrink-0 rounded-full bg-white px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#2C171C] dark:text-[#FF9AAB] dark:ring-[#4F252E]">
              Public Demo
            </span>
          </div>

          <div className="mt-3 space-y-1 rounded-xl border border-[#F2CBD2]/80 bg-white px-3 py-2 text-[11px] dark:border-[#4F252E] dark:bg-[#1A1A1E]">
            <p className="flex items-center justify-between gap-2">
              <span className="text-[#5A464C] dark:text-[#A1A1AA]">Email</span>
              <code className="font-mono font-semibold text-[#24171B] dark:text-[#F4F4F5]">
                {PUBLIC_DEMO_EMAIL}
              </code>
            </p>
            <p className="flex items-center justify-between gap-2">
              <span className="text-[#5A464C] dark:text-[#A1A1AA]">Password</span>
              <code className="font-mono font-semibold text-[#24171B] dark:text-[#F4F4F5]">
                {PUBLIC_DEMO_PASSWORD}
              </code>
            </p>
          </div>

          <button
            type="button"
            disabled={submitting}
            onClick={() => void handleDemoLogin()}
            className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-[#C8102E]/30 bg-white py-2.5 text-xs font-bold text-[#C8102E] transition hover:bg-[#FFE3E7] disabled:opacity-50 dark:border-[#4F252E] dark:bg-[#2C171C] dark:text-[#FF9AAB] dark:hover:bg-[#381C22]"
          >
            <Sparkles className="h-3.5 w-3.5" /> Log in with Judge Demo Account
          </button>
        </section>

        <p className="mt-5 text-center text-xs text-[#5A464C] dark:text-[#C4C4CC]">
          New to Twiggy Genie?{' '}
          <Link to="/signup" className="font-bold text-[#C8102E] hover:underline dark:text-[#F0F0F3]">
            Create an account
          </Link>
        </p>
      </div>
    </div>
  )
}
