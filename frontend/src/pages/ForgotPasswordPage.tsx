import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertCircle, CheckCircle2, KeyRound, Loader2, Mail } from 'lucide-react'
import { api } from '../services/api'

export function ForgotPasswordPage() {
  const navigate = useNavigate()
  const [step, setStep] = useState<'request' | 'reset'>('request')
  const [email, setEmail] = useState('')
  const [otp, setOtp] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [infoMsg, setInfoMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const handleRequestOtp = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const res = await api.forgotPassword(email.trim().toLowerCase())
      setInfoMsg(res.message)
      setStep('reset')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send reset code.')
    } finally {
      setSubmitting(false)
    }
  }

  const handleReset = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters long.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    setSubmitting(true)
    try {
      await api.resetPassword({
        email: email.trim().toLowerCase(),
        otp: otp.replace(/\D/g, '').slice(0, 6),
        new_password: newPassword,
        confirm_password: confirmPassword,
      })
      navigate('/login', { replace: true, state: { resetSuccess: true } })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reset password.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-[75vh] max-w-md items-center px-4 py-12">
      <div className="w-full rounded-3xl border border-[var(--tg-border)] bg-[var(--tg-surface)] p-8 shadow-sm">
        <div className="text-center">
          <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]">
            <KeyRound className="h-6 w-6" />
          </span>
          <h1 className="mt-4 font-display text-2xl font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
            Reset your password
          </h1>
          <p className="mt-1.5 text-xs text-[#5A464C] dark:text-[#C4C4CC]">
            {step === 'request'
              ? 'We will email you a 6-digit verification code.'
              : 'Enter the 6-digit code from your email and choose a new password.'}
          </p>
        </div>

        {infoMsg && (
          <div className="mt-4 flex items-start gap-2 rounded-2xl bg-[#FFF1F3] p-3 text-xs text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#242429] dark:text-[#F0F0F3]">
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

        {step === 'request' ? (
          <form onSubmit={handleRequestOtp} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="fp-email"
                className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
              >
                Email address
              </label>
              <div className="relative mt-1.5">
                <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#C8102E]" />
                <input
                  id="fp-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-2.5 pl-10 pr-3.5 text-sm outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E]"
                  placeholder="you@example.com"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-3 text-sm font-bold text-white transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E]"
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
              {submitting ? 'Sending code...' : 'Send Reset Code'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleReset} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="rp-otp"
                className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
              >
                6-digit reset code
              </label>
              <input
                id="rp-otp"
                type="text"
                inputMode="numeric"
                maxLength={6}
                required
                value={otp}
                onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
                className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] py-2.5 text-center font-mono text-xl font-bold tracking-[0.35em] text-[#C8102E] dark:text-[#F0F0F3]"
                placeholder="000000"
              />
            </div>

            <div>
              <label
                htmlFor="rp-new-pw"
                className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
              >
                New password
              </label>
              <input
                id="rp-new-pw"
                type="password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2.5 text-sm"
                placeholder="At least 8 characters"
              />
            </div>

            <div>
              <label
                htmlFor="rp-confirm-pw"
                className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
              >
                Confirm new password
              </label>
              <input
                id="rp-confirm-pw"
                type="password"
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="mt-1.5 w-full rounded-xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-3.5 py-2.5 text-sm"
                placeholder="Re-enter new password"
              />
            </div>

            <button
              type="submit"
              disabled={submitting || otp.length !== 6}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] py-3 text-sm font-bold text-white transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E]"
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
              {submitting ? 'Updating password...' : 'Update Password'}
            </button>
          </form>
        )}

        <p className="mt-6 text-center text-xs text-[#5A464C] dark:text-[#C4C4CC]">
          Remembered your password?{' '}
          <Link to="/login" className="font-bold text-[#C8102E] hover:underline dark:text-[#F0F0F3]">
            Log in
          </Link>
        </p>
      </div>
    </div>
  )
}
