import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertCircle, AlertTriangle, Loader2, Mail, Lock, UserPlus } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { api } from '../services/api'

export function SignupPage() {
  const { signup } = useAuth()
  const navigate = useNavigate()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [emailConfigured, setEmailConfigured] = useState<boolean | null>(null)

  useEffect(() => {
    api
      .getEmailStatus()
      .then((res) => setEmailConfigured(res.configured))
      .catch(() => setEmailConfigured(null))
  }, [])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)

    if (password.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }

    setSubmitting(true)
    try {
      const res = await signup(email.trim().toLowerCase(), password, confirmPassword)
      navigate(`/verify-email?email=${encodeURIComponent(res.email)}`, {
        replace: true,
        state: {
          email: res.email,
          message: res.message,
          cooldown: res.resend_cooldown_seconds,
          expiresIn: res.expires_in_seconds,
        },
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create account.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-[78vh] max-w-md items-center px-4 py-12">
      <div className="w-full rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-8 shadow-sm">
        <div className="text-center">
          <h1 className="font-display text-2xl font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
            Create your account
          </h1>
          <p className="mt-1.5 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
            Verify your email in seconds — set your food preferences right after.
          </p>
        </div>

        {emailConfigured === false && (
          <div className="mt-5 flex items-start gap-2.5 rounded-2xl bg-amber-50 p-3.5 text-xs text-amber-900 ring-1 ring-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              <strong>Email service not configured:</strong> Set <code>RESEND_API_KEY</code> and{' '}
              <code>EMAIL_FROM</code> on the backend server to send real verification codes.
            </span>
          </div>
        )}

        {error && (
          <div className="mt-5 flex items-start gap-2 rounded-2xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label
              htmlFor="su-email"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Email address
            </label>
            <div className="relative mt-1.5">
              <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#C8102E]" />
              <input
                id="su-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-2.5 pl-10 pr-3.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                placeholder="you@example.com"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="su-password"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Password
            </label>
            <div className="relative mt-1.5">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#C8102E]" />
              <input
                id="su-password"
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-2.5 pl-10 pr-3.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                placeholder="At least 8 characters"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="su-confirm-password"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Confirm password
            </label>
            <div className="relative mt-1.5">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#C8102E]" />
              <input
                id="su-confirm-password"
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-2.5 pl-10 pr-3.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                placeholder="Re-enter password"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />}
            {submitting ? 'Sending verification code...' : 'Create Account'}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-[#5A464C] dark:text-[#C4C4CC]">
          Already have an account?{' '}
          <Link to="/login" className="font-bold text-[#C8102E] hover:underline dark:text-[#F0F0F3]">
            Log in
          </Link>
        </p>
      </div>
    </div>
  )
}
