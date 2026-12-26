import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { AlertCircle, CheckCircle2, Loader2, MailCheck, RefreshCw } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { api } from '../services/api'

interface LocationState {
  email?: string
  message?: string
  cooldown?: number
}

export function VerifyEmailPage() {
  const { verifyEmail } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const state = (location.state as LocationState | null) || null

  const initialEmail = state?.email || searchParams.get('email') || ''
  const [email, setEmail] = useState(initialEmail)
  const [otp, setOtp] = useState('')
  const [verifying, setVerifying] = useState(false)
  const [resending, setResending] = useState(false)
  const [cooldown, setCooldown] = useState(state?.cooldown ?? 60)
  const [infoMsg, setInfoMsg] = useState<string | null>(
    state?.message || 'Enter the 6-digit verification code sent to your email address.',
  )
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = window.setInterval(() => {
      setCooldown((prev) => (prev > 0 ? prev - 1 : 0))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [cooldown])

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    const cleanOtp = otp.replace(/\D/g, '').slice(0, 6)
    if (cleanOtp.length !== 6) {
      setError('Please enter the 6-digit verification code.')
      return
    }
    setVerifying(true)
    try {
      const user = await verifyEmail(email.trim().toLowerCase(), cleanOtp)
      navigate(user.onboarding_completed === false ? '/onboarding' : '/home', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed.')
    } finally {
      setVerifying(false)
    }
  }

  const handleResend = async () => {
    if (cooldown > 0 || !email.trim()) return
    setResending(true)
    setError(null)
    try {
      const res = await api.resendOtp(email.trim().toLowerCase())
      setInfoMsg(res.message)
      setCooldown(60)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not resend verification code.')
    } finally {
      setResending(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-[78vh] max-w-md items-center px-4 py-12">
      <div className="w-full rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-8 shadow-sm">
        <div className="text-center">
          <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]">
            <MailCheck className="h-6 w-6" />
          </span>
          <h1 className="mt-4 font-display text-2xl font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
            Verify your email
          </h1>
          <p className="mt-1.5 text-xs text-[#5A464C] dark:text-[#C4C4CC]">
            Codes expire in <strong>5 minutes</strong> and can only be used once.
          </p>
        </div>

        {infoMsg && (
          <div className="mt-5 flex items-start gap-2 rounded-2xl bg-[#FFF1F3] p-3 text-xs text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#242429] dark:text-[#F0F0F3] dark:ring-[#2D2D33]">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{infoMsg}</span>
          </div>
        )}

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-2xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleVerify} className="mt-6 space-y-4">
          <div>
            <label
              htmlFor="ve-email"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              Email address
            </label>
            <input
              id="ve-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2.5 text-sm outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label
              htmlFor="ve-otp"
              className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
            >
              6-digit verification code
            </label>
            <input
              id="ve-otp"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={otp}
              onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
              className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-3 text-center font-mono text-2xl font-bold tracking-[0.4em] text-[#C8102E] outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:text-[#F0F0F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
              placeholder="000000"
            />
          </div>

          <button
            type="submit"
            disabled={verifying || otp.length !== 6}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
          >
            {verifying ? <Loader2 className="h-4 w-4 animate-spin" /> : <MailCheck className="h-4 w-4" />}
            {verifying ? 'Verifying...' : 'Verify & Activate Account'}
          </button>
        </form>

        <div className="mt-5 flex items-center justify-between text-xs">
          <button
            type="button"
            disabled={cooldown > 0 || resending || !email.trim()}
            onClick={() => void handleResend()}
            className="inline-flex items-center gap-1.5 font-semibold text-[#C8102E] hover:underline disabled:cursor-not-allowed disabled:text-[#7A636A] dark:text-[#F0F0F3]"
          >
            {resending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            {cooldown > 0 ? `Resend code in ${cooldown}s` : 'Resend code'}
          </button>

          <Link to="/login" className="text-[#5A464C] hover:underline dark:text-[#C4C4CC]">
            Back to Login
          </Link>
        </div>
      </div>
    </div>
  )
}
