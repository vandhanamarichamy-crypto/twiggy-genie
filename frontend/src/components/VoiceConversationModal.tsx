import { useEffect, useRef } from 'react'
import {
  AlertCircle,
  Loader2,
  Mic,
  PhoneOff,
  Play,
  Sparkles,
  Volume2,
  VolumeX,
  Wifi,
} from 'lucide-react'
import type {
  VoiceConversationState,
  VoiceTranscriptEntry,
} from '../hooks/useVoiceConversation'

interface VoiceConversationModalProps {
  isOpen: boolean
  state: VoiceConversationState
  transport: 'websocket' | 'rest_fallback'
  wsConnected?: boolean
  sttSupported: boolean
  ttsSupported: boolean
  liveTranscript: string
  history: VoiceTranscriptEntry[]
  muted: boolean
  error: string | null
  pausedNoSpeech: boolean
  onClose: () => void
  onToggleMute: () => void
  onStopSpeaking?: () => void
  onResume: () => void
}

const PHASE_META: Record<
  VoiceConversationState,
  { label: string; sub: string; orbBg: string; ringBg: string }
> = {
  idle: {
    label: 'Ready',
    sub: 'Tap Resume Listening to keep talking.',
    orbBg: 'from-[#C8102E] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/25',
  },
  requesting_mic: {
    label: 'Requesting Microphone…',
    sub: 'Allow microphone access in your browser.',
    orbBg: 'from-[#C8102E] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/35 tg-orb-pulse',
  },
  connecting: {
    label: 'Connecting…',
    sub: 'Starting your voice conversation.',
    orbBg: 'from-[#A30D26] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/35 tg-orb-pulse',
  },
  reconnecting: {
    label: 'Reconnecting…',
    sub: 'Restoring your voice connection automatically.',
    orbBg: 'from-amber-700 to-amber-500',
    ringBg: 'bg-amber-400/25 tg-orb-pulse',
  },
  greeting: {
    label: 'Speaking',
    sub: 'Listening starts automatically when Genie finishes.',
    orbBg: 'from-[#C8102E] to-[#C8102E]',
    ringBg: 'bg-[#FFF1F3]/40 tg-orb-pulse',
  },
  listening: {
    label: 'Listening',
    sub: 'Speak naturally — Genie detects pauses automatically.',
    orbBg: 'from-[#C8102E] to-[#C8102E]',
    ringBg: 'bg-[#FFF1F3]/45 tg-orb-pulse',
  },
  processing: {
    label: 'Thinking',
    sub: 'Understanding your request.',
    orbBg: 'from-[#7F0A1D] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/40 animate-pulse',
  },
  checking_preferences: {
    label: 'Checking preferences',
    sub: 'Making sure options match your diet and allergies.',
    orbBg: 'from-[#7F0A1D] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/40 animate-pulse',
  },
  searching_restaurants: {
    label: 'Searching restaurants',
    sub: 'Finding open kitchens and eligible dishes near you.',
    orbBg: 'from-[#7F0A1D] to-[#C8102E]',
    ringBg: 'bg-[#C8102E]/40 animate-pulse',
  },
  speaking: {
    label: 'Speaking',
    sub: 'Microphone paused while Genie speaks to avoid echo.',
    orbBg: 'from-[#C8102E] to-[#C8102E]',
    ringBg: 'bg-[#FFF1F3]/50 tg-orb-pulse',
  },
  mic_unavailable: {
    label: 'Microphone unavailable',
    sub: 'You can continue ordering anytime in text chat.',
    orbBg: 'from-stone-600 to-stone-500',
    ringBg: 'bg-stone-400/20',
  },
  error: {
    label: 'Microphone unavailable',
    sub: 'Review the message below or return to text chat.',
    orbBg: 'from-rose-700 to-rose-500',
    ringBg: 'bg-rose-400/25',
  },
}

export function VoiceConversationModal({
  isOpen,
  state,
  transport,
  wsConnected = false,
  sttSupported,
  ttsSupported,
  liveTranscript,
  history,
  muted,
  error,
  pausedNoSpeech,
  onClose,
  onToggleMute,
  onStopSpeaking,
  onResume,
}: VoiceConversationModalProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const dialogRef = useRef<HTMLDivElement | null>(null)
  const closeBtnRef = useRef<HTMLButtonElement | null>(null)
  const prevFocusedRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    scrollRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [history, liveTranscript])

  // Escape-to-close, focus trap, scroll lock, and focus restoration (BUG 08).
  useEffect(() => {
    if (!isOpen) return
    prevFocusedRef.current = document.activeElement as HTMLElement | null
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.setTimeout(() => closeBtnRef.current?.focus(), 0)

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
        return
      }
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        ).filter((el) => el.offsetParent !== null)
        if (focusables.length === 0) return
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey && (document.activeElement === first || !dialogRef.current.contains(document.activeElement))) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && (document.activeElement === last || !dialogRef.current.contains(document.activeElement))) {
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
  }, [isOpen, onClose])

  if (!isOpen) return null

  const meta = PHASE_META[state]
  const showWave = state === 'listening' || state === 'speaking' || state === 'greeting'
  const isBusy =
    state === 'processing' ||
    state === 'connecting' ||
    state === 'reconnecting' ||
    state === 'checking_preferences' ||
    state === 'searching_restaurants'
  const isSpeaking = state === 'speaking' || state === 'greeting'

  return (
    <div
      ref={dialogRef}
      className="fixed inset-0 z-50 flex flex-col bg-[#111113] text-[#F4F4F5]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="voice-modal-title"
    >
      {/* Subtle deep charcoal radial atmosphere (no excessive glow) */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(circle at 50% 35%, rgba(200, 16, 46, 0.11), rgba(26, 26, 30, 0.4) 42%, rgba(17, 17, 19, 0.98) 78%)',
        }}
      />

      {/* Top bar */}
      <header className="relative z-10 flex items-center justify-between border-b border-[#FFF1F3]/10 px-5 py-4 sm:px-8">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-[#C8102E] to-[#C8102E] text-white shadow-md">
            <Sparkles className="h-4 w-4" />
          </span>
          <div>
            <h2 id="voice-modal-title" className="font-display text-sm font-extrabold tracking-tight sm:text-base">
              Twiggy Genie Live Voice
            </h2>
            <p className="flex items-center gap-1.5 text-[11px] text-[#FFF1F3]/70">
              <Wifi
                className={`h-3 w-3 ${
                  state === 'mic_unavailable' || state === 'error'
                    ? 'text-rose-400'
                    : state === 'reconnecting'
                      ? 'text-amber-300'
                      : wsConnected
                        ? 'text-emerald-400'
                        : 'text-stone-400'
                }`}
              />
              {state === 'mic_unavailable' || (state === 'error' && !wsConnected)
                ? 'Microphone unavailable'
                : state === 'requesting_mic'
                  ? 'Waiting for microphone…'
                  : state === 'connecting'
                    ? 'Connecting…'
                    : state === 'reconnecting'
                      ? 'Reconnecting…'
                      : wsConnected
                        ? 'Live voice connected'
                        : transport === 'rest_fallback'
                          ? 'Voice ready'
                          : 'Waiting to connect'}
            </p>
          </div>
        </div>

        <button
          ref={closeBtnRef}
          type="button"
          onClick={onClose}
          className="inline-flex items-center gap-1.5 rounded-full border border-[#FFF1F3]/20 bg-white/5 px-3.5 py-2 text-xs font-semibold text-[#FFFFFF] transition hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-[#FF9AAB]"
        >
          Back to Chat
        </button>
      </header>

      {/* Main full-screen layout: Central orb + Live conversation history */}
      <main className="relative z-10 mx-auto grid w-full max-w-6xl flex-1 gap-6 overflow-hidden px-5 py-6 sm:px-8 lg:grid-cols-12">
        {/* Left/Center: Animated Voice Orb */}
        <section className="flex flex-col items-center justify-center text-center lg:col-span-7">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#FFF1F3]/20 bg-[#C8102E]/35 px-4 py-1.5 text-xs font-semibold text-[#FFF1F3]">
            {isBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {state === 'listening' && <Mic className="h-3.5 w-3.5" />}
            {isSpeaking && <Volume2 className="h-3.5 w-3.5" />}
            {(state === 'error' || state === 'mic_unavailable') && <AlertCircle className="h-3.5 w-3.5 text-rose-300" />}
            <span>{pausedNoSpeech ? 'Paused — no speech detected' : meta.label}</span>
          </div>

          {/* Central animated orb */}
          <div className="relative my-10 flex h-52 w-52 items-center justify-center sm:h-60 sm:w-60">
            <span className={`absolute inset-0 rounded-full ${meta.ringBg}`} />
            <span
              className={`absolute inset-6 rounded-full border border-[#FFF1F3]/25 ${
                state === 'listening' ? 'animate-ping' : ''
              }`}
            />
            <div
              className={`relative flex h-32 w-32 flex-col items-center justify-center rounded-full bg-gradient-to-br ${meta.orbBg} shadow-[0_0_60px_rgba(168,107,124,0.45)] transition-all duration-300 sm:h-36 sm:w-36`}
            >
              {showWave ? (
                <div className="flex h-10 items-center gap-1.5" aria-hidden="true">
                  {[0, 120, 240, 100, 200].map((delay, idx) => (
                    <span
                      key={idx}
                      className="tg-wave-bar h-9 w-1.5 rounded-full bg-[#FFFFFF]"
                      style={{ animationDelay: `${delay}ms` }}
                    />
                  ))}
                </div>
              ) : isBusy ? (
                <Loader2 className="h-10 w-10 animate-spin text-[#FFFFFF]" />
              ) : state === 'error' || state === 'mic_unavailable' ? (
                <AlertCircle className="h-10 w-10 text-rose-200" />
              ) : (
                <Mic className="h-10 w-10 text-[#FFFFFF]" />
              )}
            </div>
          </div>

          <p className="max-w-md text-xs text-[#FFF1F3]/75 sm:text-sm">
            {error ? (
              <span className="text-rose-200">{error}</span>
            ) : liveTranscript && state === 'listening' ? (
              <span className="text-base font-medium text-[#FFFFFF]">
                &ldquo;{liveTranscript}&rdquo;
              </span>
            ) : (
              meta.sub
            )}
          </p>

          {/* Controls */}
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            {isSpeaking && onStopSpeaking && (
              <button
                type="button"
                onClick={onStopSpeaking}
                className="inline-flex items-center gap-2 rounded-full border border-[#FFF1F3]/30 bg-white/15 px-5 py-3 text-xs font-bold text-white transition hover:bg-white/25"
              >
                <Mic className="h-4 w-4" /> Stop Speaking
              </button>
            )}

            {(pausedNoSpeech || state === 'error' || state === 'idle') && sttSupported && (
              <button
                type="button"
                onClick={onResume}
                className="inline-flex items-center gap-2 rounded-full bg-[#C8102E] px-5 py-3 text-xs font-bold text-white shadow-lg transition hover:bg-[#E02847]"
              >
                <Play className="h-4 w-4" /> Resume Listening
              </button>
            )}

            <button
              type="button"
              onClick={onToggleMute}
              disabled={!ttsSupported}
              className={`inline-flex items-center gap-2 rounded-full px-5 py-3 text-xs font-bold transition disabled:opacity-50 ${
                muted
                  ? 'bg-amber-500/20 text-amber-200 ring-1 ring-amber-400/40'
                  : 'border border-[#FFF1F3]/25 bg-white/10 text-[#FFFFFF] hover:bg-white/15'
              }`}
            >
              {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
              {muted ? 'Unmute Voice' : 'Mute Voice'}
            </button>

            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-2 rounded-full bg-rose-600 px-6 py-3 text-xs font-bold text-white shadow-lg transition hover:bg-rose-700"
            >
              <PhoneOff className="h-4 w-4" /> End Conversation
            </button>
          </div>
        </section>

        {/* Right: Live Conversation Transcript */}
        <aside className="flex max-h-[42vh] flex-col overflow-hidden rounded-3xl border border-[#2D2D33] bg-[#1A1A1E]/95 backdrop-blur-md lg:col-span-5 lg:max-h-full">
          <div className="border-b border-[#FFF1F3]/10 px-5 py-3.5">
            <h3 className="font-display text-xs font-bold uppercase tracking-wider text-[#FFF1F3]/80">
              Live Conversation Transcript
            </h3>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
            {history.length === 0 ? (
              <p className="py-8 text-center text-xs text-[#FFF1F3]/50">
                Your voice conversation with Twiggy Genie will appear here in real time.
              </p>
            ) : (
              history.map((item) => (
                <div
                  key={item.id}
                  className={`flex ${item.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                      item.role === 'user'
                        ? 'bg-[#C8102E] text-[#FFFFFF]'
                        : 'border border-[#2D2D33] bg-[#242429] text-[#F4F4F5]'
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{item.content.replace(/\*\*|`/g, '')}</p>
                    <span className="mt-1 block text-[9px] opacity-60">{item.timestamp}</span>
                  </div>
                </div>
              ))
            )}
            <div ref={scrollRef} />
          </div>
        </aside>
      </main>

      {/* Clean customer-friendly confirmation note (technical details live in Project Walkthrough) */}
      <footer className="relative z-10 border-t border-[#FFF1F3]/10 px-5 py-2.5 text-center text-[11px] text-[#FFF1F3]/65">
        Orders always require your explicit confirmation before placement. Switch back to text chat anytime.
      </footer>
    </div>
  )
}
