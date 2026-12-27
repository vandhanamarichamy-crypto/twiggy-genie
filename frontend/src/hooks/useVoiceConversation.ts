import { useCallback, useEffect, useRef, useState } from 'react'
import { API_BASE_URL, getStoredToken } from '../services/api'
import type { ChatResponse } from '../types/api'

export type VoiceConversationState =
  | 'idle'
  | 'requesting_mic'
  | 'connecting'
  | 'reconnecting'
  | 'greeting'
  | 'listening'
  | 'processing'
  | 'searching_restaurants'
  | 'checking_preferences'
  | 'speaking'
  | 'mic_unavailable'
  | 'error'

export interface VoiceTranscriptEntry {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

interface SpeechRecognitionAlternativeLike {
  transcript: string
}
interface SpeechRecognitionResultLike {
  isFinal: boolean
  0: SpeechRecognitionAlternativeLike
}
interface SpeechRecognitionEventLike {
  resultIndex: number
  results: ArrayLike<SpeechRecognitionResultLike>
}
interface SpeechRecognitionErrorEventLike {
  error: string
}
interface SpeechRecognitionLike {
  lang: string
  interimResults: boolean
  continuous: boolean
  onresult: ((event: SpeechRecognitionEventLike) => void) | null
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}
type SpeechCtor = new () => SpeechRecognitionLike

function getSpeechRecognitionCtor(): SpeechCtor | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as {
    SpeechRecognition?: SpeechCtor
    webkitSpeechRecognition?: SpeechCtor
  }
  return w.SpeechRecognition || w.webkitSpeechRecognition || null
}

function buildVoiceWsUrl(): string {
  const wsBase = API_BASE_URL.replace(/^http/i, 'ws')
  return `${wsBase}/api/voice/ws`
}

export function cleanTextForVoice(raw: string): string {
  return raw
    .replace(/CNF-[A-Z0-9]+/gi, 'the confirmation code on screen')
    .replace(/ORD-[A-Z0-9-]+/gi, 'your order')
    .replace(/\(\s*`?[RD]\d{3,5}`?\s*\)/gi, '')
    .replace(/\b[RD]\d{3,5}\b/g, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/[#*_~]+/g, '')
    .replace(/\n+/g, '. ')
    .replace(/\s+/g, ' ')
    .replace(/\.\s*\./g, '.')
    .trim()
}

function pickPreferredVoice(): SpeechSynthesisVoice | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null
  const voices = window.speechSynthesis.getVoices()
  if (!voices.length) return null
  const priorities = [
    (v: SpeechSynthesisVoice) => /en-IN/i.test(v.lang) && /natural|google|neural|heera|neerja/i.test(v.name),
    (v: SpeechSynthesisVoice) => /en-IN/i.test(v.lang),
    (v: SpeechSynthesisVoice) => /en-(GB|US)/i.test(v.lang) && /natural|google|samantha|aria|jenny/i.test(v.name),
    (v: SpeechSynthesisVoice) => /en/i.test(v.lang),
  ]
  for (const pred of priorities) {
    const match = voices.find(pred)
    if (match) return match
  }
  return voices[0]
}

function nowLabel(): string {
  return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export interface UseVoiceConversationOptions {
  /** Fallback REST handler (exact same /api/chat flow) if WebSocket is blocked or unavailable. */
  onFallbackChat: (transcript: string) => Promise<ChatResponse | null>
  /** Callback invoked on every agent turn response so ChatPage stays synchronized (cart, cards, traces). */
  onAgentResponse?: (res: ChatResponse, userText: string) => void
  /** Current conversation ID if resuming an existing thread. */
  conversationId?: string | null
}

// Natural-pause timeout lets users pause briefly between multi-sentence thoughts without getting cut off!
const SILENCE_COMMIT_MS = 1350
const DUPLICATE_WINDOW_MS = 2800
const MAX_CONSECUTIVE_NO_SPEECH = 3

export function useVoiceConversation({
  onFallbackChat,
  onAgentResponse,
  conversationId,
}: UseVoiceConversationOptions) {
  const sttSupported = Boolean(getSpeechRecognitionCtor())
  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window

  const [isOpen, setIsOpen] = useState(false)
  const [state, setState] = useState<VoiceConversationState>('idle')
  const [transport, setTransport] = useState<'websocket' | 'rest_fallback'>('websocket')
  const [wsConnected, setWsConnected] = useState(false)
  const [liveTranscript, setLiveTranscript] = useState('')
  const [lastAgentReply, setLastAgentReply] = useState('')
  const [history, setHistory] = useState<VoiceTranscriptEntry[]>([])
  const [muted, setMuted] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pausedNoSpeech, setPausedNoSpeech] = useState(false)

  const activeRef = useRef(false)
  const mutedRef = useRef(false)
  const stateRef = useRef<VoiceConversationState>('idle')
  const wsRef = useRef<WebSocket | null>(null)
  const wsReadyRef = useRef(false)
  const convIdRef = useRef<string | null>(conversationId || null)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const silenceTimerRef = useRef<number | null>(null)
  const resumeTimerRef = useRef<number | null>(null)
  const pendingTranscriptRef = useRef('')
  const submissionLockRef = useRef(false)
  const lastSubmittedRef = useRef<{ text: string; at: number }>({ text: '', at: 0 })
  const noSpeechCountRef = useRef(0)
  const pausedNoSpeechRef = useRef(false)
  const lastSentUserTextRef = useRef('')
  const reconnectAttemptsRef = useRef(0)
  const reconnectTimerRef = useRef<number | null>(null)
  const progressTimerRef = useRef<number | null>(null)
  const manualCloseRef = useRef(false)

  const onFallbackRef = useRef(onFallbackChat)
  const onAgentResponseRef = useRef(onAgentResponse)

  useEffect(() => {
    onFallbackRef.current = onFallbackChat
  }, [onFallbackChat])

  useEffect(() => {
    onAgentResponseRef.current = onAgentResponse
  }, [onAgentResponse])

  useEffect(() => {
    convIdRef.current = conversationId || null
  }, [conversationId])

  useEffect(() => {
    mutedRef.current = muted
  }, [muted])

  // Warm up browser voice list early so the greeting selects a natural voice.
  useEffect(() => {
    if (ttsSupported) {
      window.speechSynthesis.getVoices()
    }
  }, [ttsSupported])

  const setPhase = useCallback((next: VoiceConversationState) => {
    stateRef.current = next
    setState(next)
  }, [])

  const clearTimers = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = null
    }
    if (resumeTimerRef.current !== null) {
      window.clearTimeout(resumeTimerRef.current)
      resumeTimerRef.current = null
    }
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
    if (progressTimerRef.current !== null) {
      window.clearTimeout(progressTimerRef.current)
      progressTimerRef.current = null
    }
  }, [])

  const abortRecognition = useCallback(() => {
    const rec = recognitionRef.current
    recognitionRef.current = null
    if (rec) {
      rec.onresult = null
      rec.onerror = null
      rec.onend = null
      try {
        rec.abort()
      } catch {
        // Ignore teardown errors.
      }
    }
  }, [])

  const cancelSpeech = useCallback(() => {
    if (!ttsSupported) return
    try {
      window.speechSynthesis.cancel()
    } catch {
      // Ignore cancellation issues.
    }
  }, [ttsSupported])

  const closeSocket = useCallback(() => {
    wsReadyRef.current = false
    setWsConnected(false)
    const ws = wsRef.current
    wsRef.current = null
    manualCloseRef.current = true
    if (ws) {
      ws.onopen = null
      ws.onmessage = null
      ws.onerror = null
      ws.onclose = null
      try {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: 'end' }))
        }
        ws.close(1000)
      } catch {
        // Ignore close errors.
      }
    }
  }, [])

  const beginListeningRef = useRef<() => void>(() => {})

  const scheduleResumeListening = useCallback(
    (delayMs = 350) => {
      if (resumeTimerRef.current !== null) {
        window.clearTimeout(resumeTimerRef.current)
      }
      if (!activeRef.current) return
      resumeTimerRef.current = window.setTimeout(() => {
        if (!activeRef.current) return
        if (stateRef.current === 'speaking' || stateRef.current === 'greeting' || stateRef.current === 'processing') {
          return
        }
        beginListeningRef.current()
      }, delayMs)
    },
    [],
  )

  const speakThenListen = useCallback(
    (replyText: string, phaseLabel: 'greeting' | 'speaking' = 'speaking') => {
      setLastAgentReply(replyText)
      setHistory((prev) => [
        ...prev,
        { id: `a-${Date.now()}-${prev.length}`, role: 'assistant', content: replyText, timestamp: nowLabel() },
      ])

      if (!activeRef.current) return
      // Echo prevention: ensure mic recognition is completely stopped before speaking.
      abortRecognition()
      cancelSpeech()

      if (mutedRef.current || !ttsSupported) {
        setPhase('listening')
        scheduleResumeListening(350)
        return
      }

      const clean = cleanTextForVoice(replyText)
      if (!clean) {
        setPhase('listening')
        scheduleResumeListening(300)
        return
      }

      setPhase(phaseLabel)
      try {
        const utterance = new SpeechSynthesisUtterance(clean)
        const voice = pickPreferredVoice()
        if (voice) utterance.voice = voice
        utterance.lang = voice?.lang || 'en-IN'
        utterance.rate = 1.01
        utterance.pitch = 1.0

        // Safety timer in case a browser swallows onend.
        let finished = false
        const finish = () => {
          if (finished) return
          finished = true
          if (!activeRef.current) return
          setPhase('listening')
          scheduleResumeListening(320)
        }
        utterance.onend = finish
        utterance.onerror = finish
        window.speechSynthesis.speak(utterance)
      } catch {
        setPhase('listening')
        scheduleResumeListening(400)
      }
    },
    [abortRecognition, cancelSpeech, scheduleResumeListening, setPhase, ttsSupported],
  )

  const handleAgentPayload = useCallback(
    (res: ChatResponse) => {
      submissionLockRef.current = false
      if (res.conversation_id) {
        convIdRef.current = res.conversation_id
      }
      if (onAgentResponseRef.current) {
        onAgentResponseRef.current(res, lastSentUserTextRef.current)
      }
      if (!activeRef.current) return
      speakThenListen(res.reply, 'speaking')
    },
    [speakThenListen],
  )

  const submitUtterance = useCallback(
    async (rawText: string) => {
      const text = rawText.trim()
      if (!text || !activeRef.current || submissionLockRef.current) return

      const now = Date.now()
      const norm = text.toLowerCase()
      if (
        norm === lastSubmittedRef.current.text &&
        now - lastSubmittedRef.current.at < DUPLICATE_WINDOW_MS
      ) {
        scheduleResumeListening(350)
        return
      }

      // Lock BEFORE sending to guarantee zero duplicate utterances.
      submissionLockRef.current = true
      lastSubmittedRef.current = { text: norm, at: now }
      lastSentUserTextRef.current = text
      noSpeechCountRef.current = 0
      pendingTranscriptRef.current = ''
      clearTimers()
      abortRecognition()
      setLiveTranscript(text)
      setError(null)
      setPausedNoSpeech(false)
      pausedNoSpeechRef.current = false
      setHistory((prev) => [
        ...prev,
        { id: `u-${Date.now()}-${prev.length}`, role: 'user', content: text, timestamp: nowLabel() },
      ])
      setPhase('processing')
      if (progressTimerRef.current !== null) {
        window.clearTimeout(progressTimerRef.current)
      }
      progressTimerRef.current = window.setTimeout(() => {
        if (!activeRef.current || !submissionLockRef.current) return
        setPhase('checking_preferences')
        progressTimerRef.current = window.setTimeout(() => {
          if (!activeRef.current || !submissionLockRef.current) return
          setPhase('searching_restaurants')
        }, 1200)
      }, 900)

      // Primary path: authenticated backend WebSocket /api/voice/ws
      const ws = wsRef.current
      if (ws && wsReadyRef.current && ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(
            JSON.stringify({
              type: 'utterance',
              text,
              conversation_id: convIdRef.current,
            }),
          )
          return
        } catch {
          // Fall through cleanly to REST /api/chat if socket send fails.
        }
      }

      // Seamless REST fallback (exact same LangGraph + MCP + guardrails backend).
      setTransport('rest_fallback')
      try {
        const res = await onFallbackRef.current(text)
        if (!activeRef.current) return
        if (res) {
          handleAgentPayload(res)
        } else {
          submissionLockRef.current = false
          setError('Genie could not respond right now. Tap Resume to try again.')
          setPhase('error')
        }
      } catch (err) {
        submissionLockRef.current = false
        if (!activeRef.current) return
        setError(err instanceof Error ? err.message : 'Voice request failed.')
        setPhase('error')
      }
    },
    [abortRecognition, clearTimers, handleAgentPayload, scheduleResumeListening, setPhase],
  )

  const beginListening = useCallback(() => {
    if (!activeRef.current) return
    if (
      submissionLockRef.current ||
      stateRef.current === 'speaking' ||
      stateRef.current === 'greeting' ||
      stateRef.current === 'searching_restaurants' ||
      stateRef.current === 'checking_preferences'
    ) {
      return
    }

    const Ctor = getSpeechRecognitionCtor()
    if (!Ctor) {
      setError('Speech recognition is not supported in this browser. Try Chrome or Edge, or use text chat.')
      setPhase('error')
      return
    }

    clearTimers()
    abortRecognition()
    cancelSpeech()
    pendingTranscriptRef.current = ''
    setLiveTranscript('')
    setPausedNoSpeech(false)
    pausedNoSpeechRef.current = false
    setError(null)

    try {
      const rec = new Ctor()
      rec.lang = 'en-IN'
      rec.interimResults = true
      // Keep continuous=true so natural mid-sentence pauses don't prematurely end the turn!
      rec.continuous = true

      rec.onresult = (event) => {
        if (!activeRef.current || submissionLockRef.current) return
        const parts: string[] = []
        for (let i = 0; i < event.results.length; i += 1) {
          parts.push(event.results[i][0].transcript)
        }
        const combined = parts.join(' ').replace(/\s+/g, ' ').trim()
        if (!combined) return
        pendingTranscriptRef.current = combined
        setLiveTranscript(combined)
        noSpeechCountRef.current = 0

        // Debounced end-of-utterance detection: commit after natural pause.
        if (silenceTimerRef.current !== null) {
          window.clearTimeout(silenceTimerRef.current)
        }
        silenceTimerRef.current = window.setTimeout(() => {
          if (activeRef.current && !submissionLockRef.current && pendingTranscriptRef.current.trim()) {
            void submitUtterance(pendingTranscriptRef.current)
          }
        }, SILENCE_COMMIT_MS)
      }

      rec.onerror = (event) => {
        if (!activeRef.current) return
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          activeRef.current = false
          setError('Microphone permission was denied. Allow mic access in your browser settings to talk with Genie.')
          setPhase('error')
          return
        }
        if (event.error === 'no-speech') {
          noSpeechCountRef.current += 1
          if (noSpeechCountRef.current >= MAX_CONSECUTIVE_NO_SPEECH) {
            pausedNoSpeechRef.current = true
            setPausedNoSpeech(true)
            setPhase('idle')
          } else {
            scheduleResumeListening(400)
          }
          return
        }
        if (event.error !== 'aborted') {
          setError(`Voice capture error (${event.error}). Tap Resume Listening to retry.`)
          setPhase('error')
        }
      }

      rec.onend = () => {
        if (!activeRef.current) return
        if (submissionLockRef.current || stateRef.current === 'speaking' || stateRef.current === 'greeting') {
          return
        }
        const captured = pendingTranscriptRef.current.trim()
        if (captured) {
          void submitUtterance(captured)
        } else if (!pausedNoSpeechRef.current && stateRef.current === 'listening') {
          if (noSpeechCountRef.current >= MAX_CONSECUTIVE_NO_SPEECH) {
            pausedNoSpeechRef.current = true
            setPausedNoSpeech(true)
            setPhase('idle')
          } else {
            scheduleResumeListening(320)
          }
        }
      }

      recognitionRef.current = rec
      setPhase('listening')
      rec.start()
    } catch {
      setError('Could not start microphone listening. Please try again or use text chat.')
      setPhase('error')
    }
  }, [abortRecognition, cancelSpeech, clearTimers, scheduleResumeListening, setPhase, submitUtterance])

  useEffect(() => {
    beginListeningRef.current = beginListening
  }, [beginListening])

  const openWebSocketAndGreet = useCallback(() => {
    const token = getStoredToken()
    if (!token) {
      setTransport('rest_fallback')
      speakThenListen("Hi! I'm Twiggy Genie. What would you like to eat today?", 'greeting')
      return
    }

    setPhase('connecting')
    manualCloseRef.current = false
    let settled = false

    const fallbackStart = () => {
      if (settled || !activeRef.current) return
      settled = true
      closeSocket()
      setTransport('rest_fallback')
      speakThenListen("Hi! I'm Twiggy Genie. What would you like to eat today?", 'greeting')
    }

    const connectTimer = window.setTimeout(fallbackStart, 4500)

    try {
      const ws = new WebSocket(buildVoiceWsUrl())
      wsRef.current = ws

      ws.onopen = () => {
        if (!activeRef.current) {
          ws.close(1000)
          return
        }
        ws.send(JSON.stringify({ type: 'auth', token }))
      }

      ws.onmessage = (event) => {
        if (!activeRef.current) return
        try {
          const msg = JSON.parse(String(event.data)) as Record<string, unknown>
          if (msg.type === 'ready') {
            window.clearTimeout(connectTimer)
            settled = true
            wsReadyRef.current = true
            setWsConnected(true)
            setTransport('websocket')
            if (typeof msg.conversation_id === 'string' && msg.conversation_id) {
              convIdRef.current = msg.conversation_id
            }
            const wasReconnect = reconnectAttemptsRef.current > 0
            reconnectAttemptsRef.current = 0
            if (wasReconnect) {
              setPhase('listening')
              scheduleResumeListening(250)
            } else {
              const greeting =
                typeof msg.greeting === 'string' && msg.greeting
                  ? msg.greeting
                  : "Hi! I'm Twiggy Genie. What would you like to eat today?"
              speakThenListen(greeting, 'greeting')
            }
          } else if (msg.type === 'status' && msg.status === 'processing') {
            setPhase('processing')
      if (progressTimerRef.current !== null) {
        window.clearTimeout(progressTimerRef.current)
      }
      progressTimerRef.current = window.setTimeout(() => {
        if (!activeRef.current || !submissionLockRef.current) return
        setPhase('checking_preferences')
        progressTimerRef.current = window.setTimeout(() => {
          if (!activeRef.current || !submissionLockRef.current) return
          setPhase('searching_restaurants')
        }, 1200)
      }, 900)
          } else if (msg.type === 'response') {
            handleAgentPayload(msg as unknown as ChatResponse)
          } else if (msg.type === 'error') {
            submissionLockRef.current = false
            setError(String(msg.detail || 'Voice session error.'))
            setPhase('error')
          }
        } catch {
          // Ignore malformed non-JSON frame.
        }
      }

      ws.onerror = () => {
        window.clearTimeout(connectTimer)
        if (!wsReadyRef.current) {
          fallbackStart()
        } else if (activeRef.current) {
          setTransport('rest_fallback')
        }
      }

      ws.onclose = () => {
        window.clearTimeout(connectTimer)
        wsReadyRef.current = false
        setWsConnected(false)
        if (!activeRef.current || manualCloseRef.current) return
        if (!settled) {
          fallbackStart()
          return
        }
        // Mid-conversation drop: attempt bounded reconnect before falling back to REST.
        if (reconnectAttemptsRef.current < 2) {
          reconnectAttemptsRef.current += 1
          const backoff = 800 * reconnectAttemptsRef.current
          setPhase('reconnecting')
          reconnectTimerRef.current = window.setTimeout(() => {
            if (!activeRef.current || manualCloseRef.current) return
            openWebSocketAndGreet()
          }, backoff)
        } else {
          setTransport('rest_fallback')
          if (!submissionLockRef.current && stateRef.current === 'reconnecting') {
            setPhase('listening')
            scheduleResumeListening(300)
          }
        }
      }
    } catch {
      window.clearTimeout(connectTimer)
      fallbackStart()
    }
  }, [closeSocket, handleAgentPayload, setPhase, speakThenListen])

  const start = useCallback(async () => {
    setIsOpen(true)
    setError(null)
    setHistory([])
    setLiveTranscript('')
    setLastAgentReply('')
    setWsConnected(false)
    setPausedNoSpeech(false)
    pausedNoSpeechRef.current = false
    noSpeechCountRef.current = 0
    submissionLockRef.current = false
    activeRef.current = true

    if (!sttSupported) {
      activeRef.current = false
      setError(
        'Voice input isn\'t available in this browser. Switch to Chrome or Edge, or continue with text chat.',
      )
      setPhase('mic_unavailable')
      return
    }

    setPhase('requesting_mic')
    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        // Release probe track immediately so Web Speech API binds the mic cleanly.
        stream.getTracks().forEach((t) => t.stop())
      } catch (err) {
        activeRef.current = false
        const name = err instanceof Error ? err.name : ''
        const isUnavailable = name === 'NotFoundError' || name === 'NotReadableError' || name === 'DevicesNotFoundError'
        setError(
          isUnavailable
            ? 'No working microphone was detected. Connect a microphone or continue using text chat.'
            : 'Microphone permission was denied. Allow microphone access in your browser settings to talk with Genie.',
        )
        setPhase(isUnavailable ? 'mic_unavailable' : 'error')
        return
      }
    }

    if (!activeRef.current) return
    openWebSocketAndGreet()
  }, [openWebSocketAndGreet, setPhase, sttSupported])

  const stop = useCallback(() => {
    activeRef.current = false
    submissionLockRef.current = false
    pendingTranscriptRef.current = ''
    noSpeechCountRef.current = 0
    pausedNoSpeechRef.current = false
    clearTimers()
    abortRecognition()
    cancelSpeech()
    closeSocket()
    setLiveTranscript('')
    setPausedNoSpeech(false)
    setError(null)
    setPhase('idle')
    setIsOpen(false)
  }, [abortRecognition, cancelSpeech, clearTimers, closeSocket, setPhase])

  const toggleMute = useCallback(() => {
    setMuted((prev) => {
      const next = !prev
      mutedRef.current = next
      if (next && (stateRef.current === 'speaking' || stateRef.current === 'greeting')) {
        cancelSpeech()
        if (activeRef.current) {
          setPhase('listening')
          scheduleResumeListening(250)
        }
      }
      return next
    })
  }, [cancelSpeech, scheduleResumeListening, setPhase])

  const stopSpeaking = useCallback(() => {
    cancelSpeech()
    if (activeRef.current && (stateRef.current === 'speaking' || stateRef.current === 'greeting')) {
      setPhase('listening')
      scheduleResumeListening(200)
    }
  }, [cancelSpeech, scheduleResumeListening, setPhase])

  const resumeListening = useCallback(() => {
    activeRef.current = true
    noSpeechCountRef.current = 0
    pausedNoSpeechRef.current = false
    setPausedNoSpeech(false)
    setError(null)
    beginListening()
  }, [beginListening])

  useEffect(() => {
    return () => {
      activeRef.current = false
      clearTimers()
      abortRecognition()
      cancelSpeech()
      closeSocket()
    }
  }, [abortRecognition, cancelSpeech, clearTimers, closeSocket])

  return {
    sttSupported,
    ttsSupported,
    isOpen,
    state,
    transport,
    wsConnected,
    liveTranscript,
    lastAgentReply,
    history,
    muted,
    error,
    pausedNoSpeech,
    start,
    stop,
    toggleMute,
    stopSpeaking,
    resumeListening,
  }
}
