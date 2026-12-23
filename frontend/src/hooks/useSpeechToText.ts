import { useCallback, useEffect, useRef, useState } from 'react'

interface SpeechRecognitionAlternativeLike {
  transcript: string
}
interface SpeechRecognitionResultLike {
  isFinal: boolean
  0: SpeechRecognitionAlternativeLike
}
interface SpeechRecognitionEventLike {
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

export function useSpeechToText() {
  const ctor = getSpeechRecognitionCtor()
  const supported = Boolean(ctor)
  const [listening, setListening] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [error, setError] = useState<string | null>(null)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.abort()
      } catch {
        // Ignore teardown errors.
      }
    }
  }, [])

  const start = useCallback(() => {
    const Ctor = getSpeechRecognitionCtor()
    if (!Ctor) {
      setError('Speech recognition is not supported in this browser. Try Chrome/Edge or type below.')
      return
    }
    setError(null)
    try {
      const recognition = new Ctor()
      recognition.lang = 'en-IN'
      recognition.interimResults = true
      recognition.continuous = false

      recognition.onresult = (event) => {
        const parts: string[] = []
        for (let i = 0; i < event.results.length; i += 1) {
          parts.push(event.results[i][0].transcript)
        }
        setTranscript(parts.join(' ').trim())
      }

      recognition.onerror = (event) => {
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          setError('Microphone permission was denied. Please allow mic access or type your message.')
        } else if (event.error === 'no-speech') {
          setError('No speech detected. Try speaking again or edit the box below.')
        } else if (event.error !== 'aborted') {
          setError(`Voice capture error (${event.error}). You can type or edit manually.`)
        }
        setListening(false)
      }

      recognition.onend = () => {
        setListening(false)
      }

      recognitionRef.current = recognition
      setListening(true)
      recognition.start()
    } catch {
      setError('Could not start microphone recognition. You can still type normally.')
      setListening(false)
    }
  }, [])

  const stop = useCallback(() => {
    try {
      recognitionRef.current?.stop()
    } catch {
      // Ignore stop errors.
    }
    setListening(false)
  }, [])

  const clear = useCallback(() => {
    setTranscript('')
    setError(null)
  }, [])

  return {
    supported,
    listening,
    transcript,
    setTranscript,
    error,
    start,
    stop,
    clear,
  }
}
