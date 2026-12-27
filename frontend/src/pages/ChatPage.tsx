import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AudioLines,
  BotMessageSquare,
  CheckCircle2,
  Clock,
  ExternalLink,
  Flame,
  Loader2,
  MessageSquarePlus,
  Mic,
  MicOff,
  PackageCheck,
  Plus,
  Send,
  ShieldAlert,
  ShoppingBag,
  Sparkles,
  Star,
  Store,
  Trash2,
  Volume2,
  VolumeX,
} from 'lucide-react'
import { AgentTracePanel } from '../components/AgentTracePanel'
import { VoiceConversationModal } from '../components/VoiceConversationModal'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { useSpeechToText } from '../hooks/useSpeechToText'
import { useTextToSpeech } from '../hooks/useTextToSpeech'
import { useVoiceConversation } from '../hooks/useVoiceConversation'
import { api } from '../services/api'
import type {
  ChatDishCard,
  ChatResponse,
  ConversationSummary,
  GuardrailEventItem,
  LatencyBreakdown,
  OrderPreviewResponse,
  OrderResponse,
  RestaurantSummary,
  ToolTraceItem,
} from '../types/api'
import { formatAllergenList } from '../utils/allergens'

interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  toolTraces?: ToolTraceItem[]
  guardrails?: GuardrailEventItem[]
  orderPreview?: OrderPreviewResponse | null
  orderResult?: OrderResponse | null
  restaurants?: RestaurantSummary[]
  dishes?: ChatDishCard[]
  orderOptions?: OrderResponse[]
}

const SUGGESTED_PROMPTS = [
  'What is currently available in Bengaluru?',
  'I want to eat chaat',
  'Suggest something spicy',
  'I want two plates of pani puri',
  'Show my cart',
  'Track my latest order',
]

function renderFormattedLine(text: string): React.ReactNode {
  // Minimal safe markdown renderer for **bold** and `code` without dangerouslySetInnerHTML.
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return (
        <strong key={idx} className="font-semibold text-stone-900">
          {part.slice(2, -2)}
        </strong>
      )
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code
          key={idx}
          className="rounded bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-[#C8102E] dark:text-[#F0F0F3]"
        >
          {part.slice(1, -1)}
        </code>
      )
    }
    return <span key={idx}>{part}</span>
  })
}

function vegBadgeClasses(vegType: string, jain: boolean): { label: string; cls: string } {
  if (jain) return { label: 'Jain', cls: 'bg-emerald-100 text-emerald-800' }
  if (vegType === 'veg') return { label: 'Veg', cls: 'bg-green-100 text-green-800' }
  if (vegType === 'egg') return { label: 'Egg', cls: 'bg-amber-100 text-amber-800' }
  return { label: 'Non-Veg', cls: 'bg-rose-100 text-rose-800' }
}

function orderStatusClasses(status: string): string {
  switch (status) {
    case 'DELIVERED':
      return 'bg-emerald-100 text-emerald-800'
    case 'CANCELLED':
      return 'bg-red-100 text-red-800'
    case 'OUT_FOR_DELIVERY':
      return 'bg-[#FFF1F3] dark:bg-[#2C171C] text-[#A30D26] dark:text-[#F0F0F3]'
    default:
      return 'bg-amber-100 text-amber-800'
  }
}

export function ChatPage() {
  const { user } = useAuth()
  const { cart, addItem, applyCartSnapshot, refreshCart, openDrawer } = useCart()
  const stt = useSpeechToText()
  const tts = useTextToSpeech()

  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeConvId, setActiveConvId] = useState<string | null>(null)
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Per-dish duplicate-click guard for interactive Add to Cart buttons inside chat cards.
  const [addingDishId, setAddingDishId] = useState<string | null>(null)
  const [addedDishIds, setAddedDishIds] = useState<Record<string, boolean>>({})

  const [lastEngine, setLastEngine] = useState<string | null>(null)
  const [lastFallbackReason, setLastFallbackReason] = useState<string | null>(null)
  const [lastTraces, setLastTraces] = useState<ToolTraceItem[]>([])
  const [lastGuardrails, setLastGuardrails] = useState<GuardrailEventItem[]>([])
  const [lastLatency, setLastLatency] = useState<LatencyBreakdown | null>(null)
  const [awaitingConfirm, setAwaitingConfirm] = useState(false)
  const [awaitingHighValue, setAwaitingHighValue] = useState(false)

  const bottomRef = useRef<HTMLDivElement | null>(null)
  const activeConvIdRef = useRef<string | null>(null)
  const sendingRef = useRef(false)

  useEffect(() => {
    activeConvIdRef.current = activeConvId
  }, [activeConvId])

  useEffect(() => {
    sendingRef.current = sending
  }, [sending])

  // Copy live voice transcript into the editable input box (user can edit before sending!).
  useEffect(() => {
    if (stt.transcript) {
      setInput(stt.transcript)
    }
  }, [stt.transcript])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending])

  const loadConversations = useCallback(async () => {
    try {
      const res = await api.listConversations()
      setConversations(res.conversations)
    } catch {
      // Non-blocking sidebar refresh.
    }
  }, [])

  useEffect(() => {
    loadConversations()
  }, [loadConversations])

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
    setAddedDishIds({})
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

  const applyAgentResponse = useCallback(
    (res: ChatResponse, userText?: string) => {
      setActiveConvId(res.conversation_id)
      activeConvIdRef.current = res.conversation_id
      setLastEngine(res.engine_used)
      setLastFallbackReason(res.fallback_reason)
      setLastTraces(res.tool_traces || [])
      setLastGuardrails(res.guardrail_events || [])
      setLastLatency(res.latency || null)
      setAwaitingConfirm(res.awaiting_confirmation)
      setAwaitingHighValue(res.awaiting_high_value_confirmation)

      setMessages((prev) => {
        const additions: UiMessage[] = []
        if (userText) {
          additions.push({
            id: `voice-u-${Date.now()}-${prev.length}`,
            role: 'user',
            content: userText,
          })
        }
        additions.push({
          id: `local-a-${Date.now()}-${prev.length}`,
          role: 'assistant',
          content: res.reply,
          toolTraces: res.tool_traces,
          guardrails: res.guardrail_events,
          orderPreview: res.order_preview,
          orderResult: res.order,
          restaurants: res.restaurants || [],
          dishes: res.dishes || [],
          orderOptions: res.order_options || [],
        })
        return [...prev, ...additions]
      })

      // Sync live cart from agent response or force refresh after order/cart tools!
      if (res.cart) {
        applyCartSnapshot(res.cart)
      } else if (
        res.order ||
        (res.tool_traces || []).some((t) =>
          ['add_to_cart', 'update_cart_item', 'remove_from_cart', 'clear_cart', 'place_order'].includes(
            t.tool,
          ),
        )
      ) {
        void refreshCart()
      }

      void loadConversations()
    },
    [applyCartSnapshot, loadConversations, refreshCart],
  )

  const sendMessage = useCallback(
    async (
      textOverride?: string,
      opts?: { skipTts?: boolean; skipUserAppend?: boolean },
    ): Promise<ChatResponse | null> => {
      const text = (textOverride ?? input).trim()
      if (!text || sendingRef.current) return null
      if (stt.listening) stt.stop()

      setInput('')
      stt.clear()
      setError(null)
      setSending(true)
      sendingRef.current = true

      if (!opts?.skipUserAppend) {
        const userMsg: UiMessage = {
          id: `local-u-${Date.now()}`,
          role: 'user',
          content: text,
        }
        setMessages((prev) => [...prev, userMsg])
      }

      try {
        const res: ChatResponse = await api.sendChatMessage(text, activeConvIdRef.current)
        if (!opts?.skipUserAppend) {
          applyAgentResponse(res)
        }
        if (tts.enabled && !opts?.skipTts) {
          tts.speak(res.reply)
        }
        return res
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Agent request failed.')
        return null
      } finally {
        setSending(false)
        sendingRef.current = false
      }
    },
    [applyAgentResponse, input, stt, tts],
  )

  // Dedicated Live Voice Conversation Mode (WebSocket /api/voice/ws -> LangGraph + MCP + REST fallback)
  const voiceMode = useVoiceConversation({
    conversationId: activeConvId,
    onFallbackChat: (transcript) => sendMessage(transcript, { skipTts: true, skipUserAppend: true }),
    onAgentResponse: (res, userText) => applyAgentResponse(res, userText),
  })

  // Real backend Add to Cart from interactive chat dish cards
  const handleCardAddToCart = async (dish: ChatDishCard) => {
    if (addingDishId) return // Prevent duplicate concurrent additions from rapid clicks.
    const qty = Math.max(1, dish.suggested_quantity || 1)
    setAddingDishId(dish.id)
    setError(null)
    try {
      const updated = await addItem(dish.id, qty)
      if (!updated) {
        // Restaurant conflict opened ReplaceCartModal; preserve current cart until user confirms.
        return
      }
      setAddedDishIds((prev) => ({ ...prev, [dish.id]: true }))
      setMessages((prev) => [
        ...prev,
        {
          id: `local-cart-ok-${Date.now()}`,
          role: 'assistant',
          content: `Added **${qty}x ${dish.name}** from **${updated.restaurant_name || dish.restaurant_name || 'restaurant'}** to your cart. Cart total is now **INR ${updated.total_amount.toFixed(2)}** (${updated.item_count} item${updated.item_count === 1 ? '' : 's'}). Say **"Show my cart"** or **"Place my order"** when ready!`,
        },
      ])
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not add dish to cart.'
      setError(msg)
      setMessages((prev) => [
        ...prev,
        {
          id: `local-cart-err-${Date.now()}`,
          role: 'assistant',
          content: `I couldn't add **${dish.name}** safely: ${msg}`,
        },
      ])
    } finally {
      setAddingDishId(null)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    void sendMessage()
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
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#C8102E] dark:bg-[#C8102E] py-2.5 text-xs font-semibold text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26]"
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
                      activeConvId === c.id
                        ? 'bg-[#FFF1F3] dark:bg-[#242429] text-[#C8102E] dark:text-[#F0F0F3]'
                        : 'text-stone-700 hover:bg-stone-50'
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
        <section className="flex h-[calc(100dvh-8.5rem)] min-h-[500px] min-w-0 flex-col overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm lg:col-span-5">
          {/* Header */}
          <div className="flex items-center justify-between gap-2 border-b border-stone-100 px-4 py-3">
            <div className="flex min-w-0 items-center gap-2">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#FFF1F3] dark:bg-[#2C171C] text-[#C8102E] dark:text-[#FF9AAB]">
                <BotMessageSquare className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <h1 className="truncate font-display text-sm font-bold text-stone-900">
                  Twiggy Genie AI
                </h1>
                <p className="truncate text-[11px] text-stone-500">
                  {(user?.is_vegan ? 'VEGAN' : user?.diet || 'veg').toUpperCase()} • {user?.city}
                  {user?.allergens.length ? ` • No ${formatAllergenList(user.allergens)}` : ''}
                </p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  if (tts.speaking) tts.stop()
                  if (stt.listening) stt.stop()
                  void voiceMode.start()
                }}
                className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-[#C8102E] to-[#C8102E] px-2.5 py-1.5 text-[11px] font-bold text-white shadow-sm transition hover:from-[#A30D26] hover:to-[#A30D26]"
                title="Start Live Voice Conversation Mode"
              >
                <AudioLines className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Start Live Conversation</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  if (tts.speaking) tts.stop()
                  tts.setEnabled((prev) => !prev)
                }}
                disabled={!tts.supported}
                className={`inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-semibold transition ${
                  tts.enabled
                    ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                    : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                } disabled:opacity-50`}
                title={
                  tts.supported ? 'Toggle auto read-aloud responses' : 'TTS unsupported in this browser'
                }
                aria-label="Toggle auto read-aloud"
              >
                {tts.enabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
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
              <div className="flex min-h-full flex-col items-center justify-center py-6 text-center">
                <Sparkles className="h-9 w-9 text-[#C8102E]" />
                <p className="mt-3 font-display text-base font-bold text-stone-800">
                  Ask Genie to find, filter, track, or order food
                </p>
                <p className="mt-1 max-w-xs text-xs text-stone-500">
                  Try natural requests by text or Live Voice Mode. Genie shows real restaurant &amp;
                  dish cards and waits for your explicit confirmation before placing orders.
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  {SUGGESTED_PROMPTS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => void sendMessage(p)}
                      className="rounded-full border border-[#F2CBD2] dark:border-[#3F3F48] bg-[#FFF1F3] dark:bg-[#242429] px-3 py-1.5 text-xs font-medium text-[#C8102E] dark:text-[#F0F0F3] transition hover:bg-[#FFF1F3] dark:bg-[#2C171C]"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m) => (
                <div key={m.id} className="space-y-2">
                  <div className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                    <div
                      className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed sm:text-sm ${
                        m.role === 'user'
                          ? 'bg-stone-900 text-white'
                          : 'border border-stone-200 bg-stone-50 text-stone-800'
                      }`}
                    >
                      <div className="space-y-1 whitespace-pre-wrap">
                        {m.content.split('\n').map((line, idx) => (
                          <div key={idx}>
                            {m.role === 'assistant' ? renderFormattedLine(line) : line}
                          </div>
                        ))}
                      </div>

                      {m.role === 'assistant' && tts.supported && (
                        <div className="mt-2 flex items-center justify-end gap-2 border-t border-stone-200/70 pt-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              tts.speaking ? tts.stop() : tts.speak(m.content, { force: true })
                            }
                            className="inline-flex items-center gap-1 text-[10px] font-semibold text-stone-500 hover:text-[#C8102E] dark:text-[#FF9AAB]"
                          >
                            {tts.speaking ? (
                              <VolumeX className="h-3 w-3" />
                            ) : (
                              <Volume2 className="h-3 w-3" />
                            )}
                            {tts.speaking ? 'Stop' : 'Play'}
                          </button>
                        </div>
                      )}

                      {m.orderPreview && (
                        <div className="mt-2 rounded-xl border border-[#F2CBD2] dark:border-[#3F3F48] bg-white p-2.5 text-[11px] text-stone-700">
                          <div className="flex items-center gap-1 font-semibold text-[#C8102E] dark:text-[#F0F0F3]">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Confirmation Ready: {m.orderPreview.confirmation_id}
                          </div>
                          <p className="mt-1">
                            Total: <strong>₹{m.orderPreview.total_amount.toFixed(2)}</strong>
                            {m.orderPreview.requires_extra_confirmation
                              ? ' (High-value: requires 2nd confirmation)'
                              : ''}
                          </p>
                        </div>
                      )}

                      {m.orderResult && (
                        <div className="mt-2 rounded-xl border border-emerald-200 bg-white p-2.5 text-[11px] text-stone-700">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-1 font-bold text-stone-900">
                              <PackageCheck className="h-3.5 w-3.5 text-emerald-600" />
                              {m.orderResult.restaurant_name}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${orderStatusClasses(
                                m.orderResult.status,
                              )}`}
                            >
                              {m.orderResult.status}
                            </span>
                          </div>
                          <div className="mt-1 flex items-center justify-between text-stone-600">
                            <span>
                              <code>{m.orderResult.id}</code> • ₹{m.orderResult.total_amount.toFixed(2)}
                            </span>
                            <Link
                              to={`/orders/${m.orderResult.id}`}
                              className="inline-flex items-center gap-0.5 font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline"
                            >
                              Track <ExternalLink className="h-3 w-3" />
                            </Link>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Multiple matching order options for tracking */}
                  {m.role === 'assistant' && m.orderOptions && m.orderOptions.length > 0 && (
                    <div className="grid gap-1.5 pl-1">
                      {m.orderOptions.map((o) => (
                        <button
                          key={o.id}
                          type="button"
                          disabled={sending}
                          onClick={() => void sendMessage(`Track order ${o.id}`)}
                          className="flex items-center justify-between gap-2 rounded-xl border border-[#F2CBD2] dark:border-[#3F3F48] bg-[#FFF1F3]/80 dark:bg-[#242429]/80 px-3 py-2 text-left text-xs transition hover:border-[#C8102E] hover:bg-[#FFF1F3] dark:bg-[#242429] disabled:opacity-50"
                        >
                          <div className="min-w-0">
                            <div className="truncate font-bold text-stone-900">
                              {o.restaurant_name}
                            </div>
                            <div className="text-[10px] text-stone-500">
                              <code>{o.id}</code> • ₹{o.total_amount.toFixed(2)}
                            </div>
                          </div>
                          <span
                            className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${orderStatusClasses(
                              o.status,
                            )}`}
                          >
                            {o.status}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Interactive Restaurant Cards (real DB records from MCP/commerce) */}
                  {m.role === 'assistant' && m.restaurants && m.restaurants.length > 0 && (
                    <div className="pl-1">
                      <p className="mb-1.5 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-stone-400">
                        <Store className="h-3 w-3" /> Restaurants ({Math.min(4, m.restaurants.length)})
                      </p>
                      <div className="grid gap-2 sm:grid-cols-2">
                        {m.restaurants.slice(0, 4).map((r) => (
                          <div
                            key={r.id}
                            className="flex flex-col justify-between rounded-xl border border-stone-200 bg-white p-2.5 text-xs shadow-sm transition hover:border-[#D8CCD0] dark:border-[#3F3F48]"
                          >
                            <div>
                              <div className="flex items-start justify-between gap-1.5">
                                <span className="line-clamp-1 font-bold text-stone-900">
                                  {r.name}
                                </span>
                                <span
                                  className={`shrink-0 rounded px-1.5 py-0.5 text-[9px] font-bold ${
                                    r.is_open
                                      ? 'bg-emerald-100 text-emerald-700'
                                      : 'bg-stone-200 text-stone-600'
                                  }`}
                                >
                                  {r.is_open ? 'OPEN' : 'CLOSED'}
                                </span>
                              </div>
                              <p className="mt-0.5 text-[10px] text-stone-500">
                                {r.cuisine} • <code>{r.id}</code>
                              </p>
                              <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] text-stone-600">
                                <span className="inline-flex items-center gap-0.5 font-semibold text-amber-700">
                                  <Star className="h-3 w-3 fill-amber-400 text-amber-400" />
                                  {r.rating.toFixed(1)}
                                </span>
                                <span className="inline-flex items-center gap-0.5">
                                  <Clock className="h-3 w-3 text-stone-400" />~{r.eta.eta_minutes}{' '}
                                  min
                                </span>
                                {r.prompt_injection_detected && (
                                  <span
                                    className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1 py-0.5 text-[9px] font-bold text-amber-800"
                                    title="Untrusted instructions in restaurant description were sanitized."
                                  >
                                    <ShieldAlert className="h-2.5 w-2.5" /> Sanitized
                                  </span>
                                )}
                              </div>
                            </div>
                            <div className="mt-2.5 flex gap-1.5">
                              <Link
                                to={`/restaurants/${r.id}`}
                                className="flex-1 rounded-lg bg-stone-900 py-1.5 text-center text-[10px] font-semibold text-white hover:bg-stone-800"
                              >
                                View Menu
                              </Link>
                              <button
                                type="button"
                                disabled={sending}
                                onClick={() => void sendMessage(`Show menu for ${r.id}`)}
                                className="rounded-lg border border-[#F2CBD2] dark:border-[#3F3F48] bg-[#FFF1F3] dark:bg-[#242429] px-2 py-1.5 text-[10px] font-semibold text-[#C8102E] dark:text-[#F0F0F3] hover:bg-[#FFF1F3] dark:bg-[#2C171C] disabled:opacity-50"
                              >
                                In Chat
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Interactive Dish Cards (real DB records + real Cart API Add to Cart) */}
                  {m.role === 'assistant' && m.dishes && m.dishes.length > 0 && (
                    <div className="pl-1">
                      <p className="mb-1.5 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-stone-400">
                        <Sparkles className="h-3 w-3 text-[#C8102E]" /> Safe Matching Dishes (
                        {m.dishes.length})
                      </p>
                      <div className="grid gap-2 sm:grid-cols-2">
                        {m.dishes.slice(0, 6).map((d) => {
                          const badge = vegBadgeClasses(d.veg_type, d.jain_friendly)
                          const qty = Math.max(1, d.suggested_quantity || 1)
                          const isAdding = addingDishId === d.id
                          const justAdded = Boolean(addedDishIds[d.id])
                          const isClosed = d.restaurant_is_open === false
                          return (
                            <div
                              key={d.id}
                              className="flex flex-col justify-between rounded-xl border border-stone-200 bg-white p-2.5 text-xs shadow-sm transition hover:border-[#D8CCD0] dark:border-[#3F3F48]"
                            >
                              <div>
                                <div className="flex items-start justify-between gap-1.5">
                                  <span className="line-clamp-2 font-bold text-stone-900">
                                    {d.name}
                                  </span>
                                  <span className="shrink-0 font-bold text-stone-900">
                                    ₹{d.price.toFixed(0)}
                                  </span>
                                </div>
                                {d.restaurant_name && (
                                  <p className="mt-0.5 truncate text-[10px] font-medium text-stone-500">
                                    {d.restaurant_name}
                                  </p>
                                )}
                                <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[9px] font-semibold">
                                  <span className={`rounded px-1.5 py-0.5 ${badge.cls}`}>
                                    {badge.label}
                                  </span>
                                  <span className="inline-flex items-center gap-0.5 rounded bg-stone-100 px-1.5 py-0.5 text-stone-600">
                                    <Flame className="h-2.5 w-2.5 text-[#C8102E]" />
                                    {d.spice_level}/5
                                  </span>
                                  <span className="inline-flex items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-amber-800">
                                    <Star className="h-2.5 w-2.5 fill-amber-400 text-amber-400" />
                                    {d.rating.toFixed(1)}
                                  </span>
                                  <span className="rounded bg-stone-100 px-1.5 py-0.5 text-stone-600">
                                    {d.prep_minutes}m
                                  </span>
                                </div>
                                {d.allergens === null ? (
                                  <p className="mt-1 text-[9px] font-semibold text-amber-700">
                                    Allergens: Unknown (verify)
                                  </p>
                                ) : d.allergens.length > 0 ? (
                                  <p className="mt-1 truncate text-[9px] text-stone-500">
                                    Contains: {formatAllergenList(d.allergens)}
                                  </p>
                                ) : (
                                  <p className="mt-1 text-[9px] text-emerald-700">
                                    No listed allergens
                                  </p>
                                )}
                              </div>
                              <div className="mt-2.5 flex gap-1.5">
                                <button
                                  type="button"
                                  disabled={isAdding || Boolean(addingDishId) || isClosed}
                                  onClick={() => void handleCardAddToCart(d)}
                                  className={`flex flex-1 items-center justify-center gap-1 rounded-lg py-1.5 text-[10px] font-bold transition disabled:cursor-not-allowed disabled:opacity-60 ${
                                    justAdded
                                      ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                                      : 'bg-[#C8102E] dark:bg-[#C8102E] text-white hover:bg-[#A30D26] dark:hover:bg-[#A30D26]'
                                  }`}
                                >
                                  {isAdding ? (
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                  ) : justAdded ? (
                                    <CheckCircle2 className="h-3 w-3" />
                                  ) : (
                                    <Plus className="h-3 w-3" />
                                  )}
                                  {isClosed
                                    ? 'Closed'
                                    : isAdding
                                      ? 'Adding…'
                                      : justAdded
                                        ? `Add ${qty} more`
                                        : qty > 1
                                          ? `Add ${qty} to Cart`
                                          : 'Add to Cart'}
                                </button>
                                <Link
                                  to={`/restaurants/${d.restaurant_id}`}
                                  className="rounded-lg border border-stone-200 bg-stone-50 px-2 py-1.5 text-[10px] font-semibold text-stone-700 hover:bg-stone-100"
                                >
                                  Menu
                                </Link>
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  )}
                </div>
              ))
            )}

            {sending && (
              <div className="flex items-center gap-2 text-xs text-stone-500">
                <Loader2 className="h-4 w-4 animate-spin text-[#C8102E] dark:text-[#FF9AAB]" />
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
                  ? 'Order ≥ ₹2,000: Confirm a second time to place order'
                  : 'Waiting for your explicit confirmation'}
              </span>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() =>
                    void sendMessage(
                      awaitingHighValue
                        ? 'Yes, I confirm this high-value order'
                        : 'Yes, place the order',
                    )
                  }
                  className="rounded-lg bg-emerald-600 px-3 py-1 font-semibold text-white hover:bg-emerald-700"
                >
                  {awaitingHighValue ? 'Final Confirm (≥₹2,000)' : 'Yes, place order'}
                </button>
                <button
                  type="button"
                  onClick={() => void sendMessage('No')}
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
            <div className="border-t border-[#F2CBD2] dark:border-[#3F3F48] bg-[#FFF1F3] dark:bg-[#242429] px-4 py-1.5 text-[11px] font-semibold text-[#C8102E] dark:text-[#F0F0F3]">
              Listening... speak clearly, then edit the text below before hitting Send.
            </div>
          )}

          {/* Input composer (text + editable voice transcript) */}
          <form
            onSubmit={handleSubmit}
            className="flex min-w-0 items-center gap-2 border-t border-stone-200 px-2.5 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:p-3"
          >
            <button
              type="button"
              onClick={() => (stt.listening ? stt.stop() : stt.start())}
              title={
                stt.supported
                  ? 'Quick voice input (editable before sending)'
                  : 'Voice input unsupported in this browser'
              }
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition ${
                stt.listening
                  ? 'animate-pulse bg-red-600 text-white'
                  : 'bg-stone-100 text-stone-700 hover:bg-[#FFF1F3] dark:bg-[#2C171C] hover:text-[#C8102E] dark:text-[#F0F0F3]'
              }`}
              aria-label={stt.listening ? 'Stop voice input' : 'Start voice input'}
            >
              {stt.listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>

            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                stt.supported ? 'Ask Genie or tap mic...' : 'Type your food request...'
              }
              className="h-10 min-w-0 flex-1 rounded-xl border border-stone-300 px-3 text-sm outline-none focus:border-[#C8102E] dark:focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:ring-[#4A1C26]"
            />

            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#C8102E] dark:bg-[#C8102E] text-white transition hover:bg-[#A30D26] dark:hover:bg-[#A30D26] disabled:bg-stone-200 disabled:text-stone-400"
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
                <ShoppingBag className="h-4 w-4 text-[#C8102E] dark:text-[#FF9AAB]" />
                Live Cart ({cart?.item_count || 0})
              </h3>
              <button
                type="button"
                onClick={openDrawer}
                className="text-xs font-semibold text-[#C8102E] dark:text-[#FF9AAB] hover:underline"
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

      {/* Dedicated Full-Screen Live Voice Conversation Mode */}
      <VoiceConversationModal
        isOpen={voiceMode.isOpen}
        state={voiceMode.state}
        transport={voiceMode.transport}
        wsConnected={voiceMode.wsConnected}
        sttSupported={voiceMode.sttSupported}
        ttsSupported={voiceMode.ttsSupported}
        liveTranscript={voiceMode.liveTranscript}
        history={voiceMode.history}
        muted={voiceMode.muted}
        error={voiceMode.error}
        pausedNoSpeech={voiceMode.pausedNoSpeech}
        onClose={voiceMode.stop}
        onToggleMute={voiceMode.toggleMute}
        onStopSpeaking={voiceMode.stopSpeaking}
        onResume={voiceMode.resumeListening}
      />
    </div>
  )
}
