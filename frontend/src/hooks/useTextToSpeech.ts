import { useCallback, useEffect, useState } from 'react'

function cleanTextForSpeech(raw: string): string {
  // Strip markdown formatting and avoid reading long internal confirmation hashes aloud.
  return raw
    .replace(/CNF-[A-Z0-9]+/gi, 'confirmation code on screen')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\n+/g, '. ')
    .trim()
}

export function useTextToSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window
  const [enabled, setEnabled] = useState(false)
  const [speaking, setSpeaking] = useState(false)

  const stop = useCallback(() => {
    if (!supported) return
    try {
      window.speechSynthesis.cancel()
    } catch {
      // Ignore cancellation issues.
    }
    setSpeaking(false)
  }, [supported])

  const speak = useCallback(
    (text: string, { force = false }: { force?: boolean } = {}) => {
      if (!supported) return
      if (!enabled && !force) return
      const clean = cleanTextForSpeech(text)
      if (!clean) return
      try {
        window.speechSynthesis.cancel()
        const utterance = new SpeechSynthesisUtterance(clean)
        utterance.lang = 'en-IN'
        utterance.rate = 1.02
        utterance.onstart = () => setSpeaking(true)
        utterance.onend = () => setSpeaking(false)
        utterance.onerror = () => setSpeaking(false)
        window.speechSynthesis.speak(utterance)
      } catch {
        setSpeaking(false)
      }
    },
    [supported, enabled],
  )

  useEffect(() => {
    return () => {
      if (supported) {
        try {
          window.speechSynthesis.cancel()
        } catch {
          // Ignore teardown errors.
        }
      }
    }
  }, [supported])

  return {
    supported,
    enabled,
    setEnabled,
    speaking,
    speak,
    stop,
  }
}
