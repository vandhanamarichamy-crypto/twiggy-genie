import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  BotMessageSquare,
  CheckCircle2,
  Loader2,
  MessageSquarePlus,
  Mic,
  MicOff,
  Send,
  ShoppingBag,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
} from 'lucide-react'
import { AgentTracePanel } from '../components/AgentTracePanel'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { useSpeechToText } from '../hooks/useSpeechToText'
import { useTextToSpeech } from '../hooks/useTextToSpeech'
import { api } from '../services/api'
import type {
  ChatResponse,
  ConversationSummary,
  GuardrailEventItem,
  LatencyBreakdown,
  OrderPreviewResponse,
  ToolTraceItem,
} from '../types/api'

interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  toolTraces?: ToolTraceItem[]
  guardrails?: GuardrailEventItem[]
  orderPreview?: OrderPreviewResponse | null
}

const SUGGESTED_PROMPTS = [
  'Find me good vegetarian restaurants in Bengaluru',
  'Show menu for R001',
  'Show my cart',
  'I want something spicy under 300',
  'Place my order',
]

function renderFormattedLine(text: string): React.ReactNode {
  // Minimal safe markdown renderer for **bold** and `code` without dangerouslySetInnerHTML.
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={idx} className="font-semibold text-stone-900">{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code key={idx} className="rounded bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-indigo-700">
          {part.slice(1, -1)}
        </code>
      )
    }
    return <span key={idx}>{part}</span>
  })
}

export function ChatPage() {
  const { user } = useAuth()
  const { cart, applyCartSnapshot, refreshCart, openDrawer } = useCart()
  const stt = useSpeechToText()
  const tts = useTextToSpeech()

  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeConvId, setActiveConvId] = useState<string | null>(null)
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [lastEngine, setLastEngine] = useState<string | null>(null)
  const [lastFallbackReason, setLastFallbackReason] = useState<string | null>(null)
  const [lastTraces, setLastTraces] = useState<ToolTraceItem[]>([])
  const [lastGuardrails, setLastGuardrails] = useState<GuardrailEventItem[]>([])
  const [lastLatency, setLastLatency] = useState<LatencyBreakdown | null>(null)
  const [awaitingConfirm, setAwaitingConfirm] = useState(false)
  const [awaitingHighValue, setAwaitingHighValue] = useState(false)

  const bottomRef = useRef<HTMLDivElement | null>(null)

  // Copy live voice transcript into the editable input box (user can edit before sending!).
  useEffect(() => {
    if (stt.transcript) {
      setInput(stt.transcript)
    }
  }, [stt.transcript])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending])

  const loadConversations = async () => {
    try {
      const res = await api.listConversations()
      setConversations(res.conversations)
    } catch {
      // Non-blocking sidebar refresh.
    }
  }

  useEffect(() => {
    loadConversations()
  }, [])

  const openConversation = async (id: string) => {
    setError(null)
    try {
      const detail = await api.getConversation(id)
      setActiveConvId(detail.id)
      const uiMsgs: UiMessage[] = detail.messages
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .map((m) => ({
          id: String(m.id),
          role: m.role as 'user' | 'assistant',
          content: m.content,
          toolTraces: m.tool_traces || undefined,
          guardrails: m.guardrail_events || undefined,
        }))
      setMessages(uiMsgs)
      const lastAssistant = [...uiMsgs].reverse().find((m) => m.role === 'assistant')
      setLastTraces(lastAssistant?.toolTraces || [])
      setLastGuardrails(lastAssistant?.guardrails || [])
      const st = detail.state_json || {}
      setAwaitingConfirm(Boolean(st.pending_confirmation_id))
      setAwaitingHighValue(st.awaiting_confirmation_stage === 'high_value_final')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open conversation.')
    }
  }

  const startNewChat = () => {
    setActiveConvId(null)
    setMessages([])
    setLastTraces([])
    setLastGuardrails([])
    setLastLatency(null)
    setLastEngine(null)
    setLastFallbackReason(null)
    setAwaitingConfirm(false)
    setAwaitingHighValue(false)
    setError(null)
    stt.clear()
  }

  const handleDeleteConv = async (id: string) => {
    try {
      await api.deleteConversation(id)
      setConversations((prev) => prev.filter((c) => c.id !== id))
      if (activeConvId === id) startNewChat()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete conversation.')
    }
  }

  const sendMessage = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim()
    if (!text || sending) return
    if (stt.listening) stt.stop()

    setInput('')
    stt.clear()
    setError(null)
    setSending(true)

    const userMsg: UiMessage = {
      id: `local-u-${Date.now()}`,
      role: 'user',
      content: text,
    }
    setMessages((prev) => [...prev, userMsg])

    try {
      const res: ChatResponse = await api.sendChatMessage(text, activeConvId)
      setActiveConvId(res.conversation_id)
      setLastEngine(res.engine_used)
      setLastFallbackReason(res.fallback_reason)
      setLastTraces(res.tool_traces)
      setLastGuardrails(res.guardrail_events)
      setLastLatency(res.latency || null)
      setAwaitingConfirm(res.awaiting_confirmation)
      setAwaitingHighValue(res.awaiting_high_value_confirmation)

      const assistantMsg: UiMessage = {
        id: `local-a-${Date.now()}`,
        role: 'assistant',
        content: res.reply,
        toolTraces: res.tool_traces,
        guardrails: res.guardrail_events,
        orderPreview: res.order_preview,
      }
      setMessages((prev) => [...prev, assistantMsg])

      // Sync live cart from agent response or force refresh after order/cart tools!
      if (res.cart) {
        applyCartSnapshot(res.cart)
      } else if (
        res.order ||
        res.tool_traces.some((t) =>
          ['add_to_cart', 'update_cart_item', 'remove_from_cart', 'clear_cart', 'place_order'].includes(t.tool),
        )
      ) {
        await refreshCart()
      }

      if (tts.enabled) {
        tts.speak(res.reply)
      }

      loadConversations()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Agent request failed.')
    } finally {
      setSending(false)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    sendMessage()
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left sidebar: Conversations */}
        <aside className="hidden lg:col-span-3 lg:block">
          <div className="sticky top-20 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <button
              type="button"
              onClick={startNewChat}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-xs font-semibold text-white transition hover:bg-orange-700"
            >
              <MessageSquarePlus className="h-4 w-4" /> New Genie Chat
            </button>

            <h3 className="mt-4 text-[11px] font-bold uppercase tracking-wider text-stone-400">
              Recent Threads
            </h3>
            <ul className="mt-2 max-h-[55vh] space-y-1 overflow-y-auto">
              {conversations.length === 0 ? (
                <li className="py-4 text-center text-xs text-stone-400">No saved chats yet.</li>
              ) : (
                conversations.map((c) => (
                  <li
                    key={c.id}
                    className={`group flex items-center justify-between gap-1 rounded-lg px-2.5 py-2 text-xs transition ${
                      activeConvId === c.id ? 'bg-orange-50 text-orange-800' : 'hover:bg-stone-50 text-stone-700'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => openConversation(c.id)}
                      className="min-w-0 flex-1 truncate text-left font-medium"
                    >
                      {c.title}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteConv(c.id)}
                      className="text-stone-300 hover:text-red-600"
                      aria-label={`Delete ${c.title}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </li>
                ))
              )}
            </ul>
          </div>
        </aside>

        {/* Center: Chat panel */}
        <section className="flex h-[calc(100vh-8.5rem)] min-h-[540px] flex-col rounded-2xl border border-stone-200 bg-white shadow-sm lg:col-span-5">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-stone-100 px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-100 text-orange-600">
                <BotMessageSquare className="h-4 w-4" />
              </span>
              <div>
                <h1 className="font-display text-sm font-bold text-stone-900">Twiggy Genie AI</h1>
                <p className="text-[11px] text-stone-500">
                  {user?.diet.toUpperCase()} • {user?.city}
                  {user?.allergens.length ? ` • No ${user.allergens.join(', ')}` : ''}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  if (tts.speaking) tts.stop()
                  tts.setEnabled((prev) => !prev)
                }}
                disabled={!tts.supported}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                  tts.enabled
                    ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                    : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                } disabled:opacity-50`}
                title={tts.supported ? 'Toggle auto read-aloud responses' : 'TTS unsupported in this browser'}
              >
                {tts.enabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
                <span className="hidden sm:inline">{tts.enabled ? 'Voice On' : 'Voice Off'}</span>
              </button>
              <button
                type="button"
                onClick={startNewChat}
                className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 lg:hidden"
                aria-label="New chat"
              >
                <MessageSquarePlus className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Messages */}
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
            {messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center text-center">
                <Sparkles className="h-9 w-9 text-orange-400" />
                <p className="mt-3 font-display text-base font-bold text-stone-800">
                  Ask Genie to find, filter, or order food
                </p>
                <p className="mt-1 max-w-xs text-xs text-stone-500">
                  Use text or voice. Every action routes through the official MCP server and waits for your confirmation before placing an order.
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  {SUGGESTED_PROMPTS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => sendMessage(p)}
                      className="rounded-full border border-orange-200 bg-orange-50 px-3 py-1.5 text-xs font-medium text-orange-800 transition hover:bg-orange-100"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m) => (
                <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div
                    className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed sm:text-sm ${
                      m.role === 'user'
                        ? 'bg-stone-900 text-white'
                        : 'border border-stone-200 bg-stone-50 text-stone-800'
                    }`}
                  >
                    <div className="space-y-1 whitespace-pre-wrap">
                      {m.content.split('\n').map((line, idx) => (
                        <div key={idx}>{m.role === 'assistant' ? renderFormattedLine(line) : line}</div>
                      ))}
                    </div>

                    {m.role === 'assistant' && tts.supported && (
                      <div className="mt-2 flex items-center justify-end gap-2 border-t border-stone-200/70 pt-1.5">
                        <button
                          type="button"
                          onClick={() => (tts.speaking ? tts.stop() : tts.speak(m.content, { force: true }))}
                          className="inline-flex items-center gap-1 text-[10px] font-semibold text-stone-500 hover:text-orange-600"
                        >
                          {tts.speaking ? <VolumeX className="h-3 w-3" /> : <Volume2 className="h-3 w-3" />}
                          {tts.speaking ? 'Stop' : 'Play'}
                        </button>
                      </div>
                    )}

                    {m.orderPreview && (
                      <div className="mt-2 rounded-xl border border-indigo-200 bg-white p-2.5 text-[11px] text-stone-700">
                        <div className="flex items-center gap-1 font-semibold text-indigo-700">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Confirmation Ready: {m.orderPreview.confirmation_id}
                        </div>
                        <p className="mt-1">
                          Total: <strong>₹{m.orderPreview.total_amount.toFixed(2)}</strong>
                          {m.orderPreview.requires_extra_confirmation ? ' (High-value: requires 2nd confirmation)' : ''}
                        </p>
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}

            {sending && (
              <div className="flex items-center gap-2 text-xs text-stone-500">
                <Loader2 className="h-4 w-4 animate-spin text-orange-600" />
                Genie is thinking and invoking MCP tools...
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* Explicit confirmation quick bar */}
          {awaitingConfirm && !sending && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-amber-200 bg-amber-50 px-4 py-2 text-xs">
              <span className="font-semibold text-amber-900">
                {awaitingHighValue
                  ? 'Order > ₹2,000: Confirm a second time to place order'
                  : 'Waiting for your explicit confirmation'}
              </span>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() =>
                    sendMessage(
                      awaitingHighValue
                        ? 'Yes, I confirm this high-value order'
                        : 'Yes, place the order',
                    )
                  }
                  className="rounded-lg bg-emerald-600 px-3 py-1 font-semibold text-white hover:bg-emerald-700"
                >
                  {awaitingHighValue ? 'Final Confirm (>₹2,000)' : 'Yes, place order'}
                </button>
                <button
                  type="button"
                  onClick={() => sendMessage('No')}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 font-semibold text-stone-700 hover:bg-stone-100"
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {/* Error & voice feedback */}
          {(error || stt.error) && (
            <div className="border-t border-red-100 bg-red-50 px-4 py-2 text-xs text-red-700">
              {error || stt.error}
            </div>
          )}

          {stt.listening && (
            <div className="border-t border-orange-200 bg-orange-50 px-4 py-1.5 text-[11px] font-semibold text-orange-800">
              Listening... speak clearly, then edit the text below before hitting Send.
            </div>
          )}

          {/* Input composer (text + editable voice transcript) */}
          <form onSubmit={handleSubmit} className="flex items-center gap-2 border-t border-stone-200 p-3">
            <button
              type="button"
              onClick={() => (stt.listening ? stt.stop() : stt.start())}
              title={stt.supported ? 'Voice input (editable before sending)' : 'Voice input unsupported in this browser'}
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition ${
                stt.listening
                  ? 'animate-pulse bg-red-600 text-white'
                  : 'bg-stone-100 text-stone-700 hover:bg-orange-100 hover:text-orange-700'
              }`}
              aria-label={stt.listening ? 'Stop voice input' : 'Start voice input'}
            >
              {stt.listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>

            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={stt.supported ? 'Type or tap mic to speak...' : 'Type your food request...'}
              className="h-10 flex-1 rounded-xl border border-stone-300 px-3.5 text-sm outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
            />

            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-orange-600 text-white transition hover:bg-orange-700 disabled:bg-stone-200 disabled:text-stone-400"
              aria-label="Send message"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </section>

        {/* Right rail: Live Cart summary + Agent Trace Panel */}
        <aside className="space-y-4 lg:col-span-4">
          {/* Live Cart mini-panel */}
          <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-1.5 font-display text-sm font-bold text-stone-900">
                <ShoppingBag className="h-4 w-4 text-orange-600" />
                Live Cart ({cart?.item_count || 0})
              </h3>
              <button
                type="button"
                onClick={openDrawer}
                className="text-xs font-semibold text-orange-600 hover:underline"
              >
                Manage
              </button>
            </div>
            {!cart || cart.items.length === 0 ? (
              <p className="mt-2 text-xs text-stone-500">Cart is empty.</p>
            ) : (
              <div className="mt-2.5 space-y-1.5 text-xs">
                <p className="font-semibold text-stone-700">{cart.restaurant_name}</p>
                {cart.items.slice(0, 4).map((i) => (
                  <div key={i.dish_id} className="flex justify-between text-stone-600">
                    <span className="truncate pr-2">
                      {i.quantity}x {i.dish_name}
                    </span>
                    <span className="font-medium text-stone-800">₹{i.line_total.toFixed(0)}</span>
                  </div>
                ))}
                <div className="flex justify-between border-t border-stone-100 pt-2 font-bold text-stone-900">
                  <span>Total</span>
                  <span>₹{cart.total_amount.toFixed(2)}</span>
                </div>
                <Link
                  to="/checkout"
                  className="mt-2 block rounded-lg bg-stone-900 py-2 text-center text-[11px] font-semibold text-white hover:bg-stone-800"
                >
                  Go to Checkout
                </Link>
              </div>
            )}
          </div>

          <AgentTracePanel
            engineUsed={lastEngine}
            fallbackReason={lastFallbackReason}
            traces={lastTraces}
            guardrails={lastGuardrails}
            latency={lastLatency}
          />
        </aside>
      </div>
    </div>
  )
}
