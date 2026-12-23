import { Link } from 'react-router-dom'
import {
  ArrowRight,
  BotMessageSquare,
  Mic,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'

export function LandingPage() {
  const { user } = useAuth()

  const features = [
    {
      icon: BotMessageSquare,
      title: 'LangGraph AI Agent',
      desc: 'Multi-turn food ordering with conversation memory, clarification prompts, and zero hallucinated dishes.',
      tint: 'bg-orange-50 text-orange-600',
    },
    {
      icon: Wrench,
      title: 'Official MCP Server (/mcp)',
      desc: 'Eight real commerce tools exposed over Streamable HTTP with Bearer JWT authentication and user isolation.',
      tint: 'bg-indigo-50 text-indigo-600',
    },
    {
      icon: ShieldCheck,
      title: 'Backend Food Safety',
      desc: 'Strict veg, Jain, eggetarian & allergen enforcement (missing data fails closed) plus prompt-injection defense.',
      tint: 'bg-emerald-50 text-emerald-600',
    },
    {
      icon: Mic,
      title: 'Voice Ordering (STT + TTS)',
      desc: 'Speak naturally, edit the transcript before sending, and route voice commands through the exact same safe agent.',
      tint: 'bg-amber-50 text-amber-600',
    },
  ]

  return (
    <div className="mx-auto max-w-7xl px-4 py-14 sm:px-6 lg:px-8">
      {/* Hero */}
      <section className="grid items-center gap-10 lg:grid-cols-2">
        <div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-orange-100 px-3 py-1 text-xs font-semibold text-orange-700">
            <Sparkles className="h-3.5 w-3.5" /> India AI Open • Round 2
          </span>
          <h1 className="mt-4 font-display text-4xl font-extrabold leading-tight tracking-tight text-stone-900 sm:text-5xl">
            Food ordering with a{' '}
            <span className="text-orange-600">real AI agent</span> you can trust.
          </h1>
          <p className="mt-4 max-w-xl text-base leading-relaxed text-stone-600">
            Meet <strong>Twiggy Genie</strong> — discover 120 restaurants and 3,000 real dishes
            across 6 Indian cities with dietary &amp; allergen protection, official MCP tool calling,
            hash-verified order confirmations, and voice ordering.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link
              to={user ? '/chat' : '/signup'}
              className="inline-flex items-center gap-2 rounded-xl bg-orange-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-700"
            >
              {user ? 'Open Genie AI Chat' : 'Get Started Free'}
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              to="/search"
              className="inline-flex items-center gap-2 rounded-xl border border-stone-300 bg-white px-5 py-3 text-sm font-semibold text-stone-800 transition hover:border-orange-300 hover:bg-orange-50"
            >
              Browse Restaurants
            </Link>
          </div>
        </div>

        {/* Clean visual workflow card */}
        <div className="rounded-3xl border border-stone-200 bg-white p-6 shadow-lg">
          <div className="flex items-center justify-between border-b border-stone-100 pb-3">
            <span className="font-display text-sm font-bold text-stone-900">
              Live Agent Execution Flow
            </span>
            <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700">
              MCP Streamable HTTP
            </span>
          </div>
          <ol className="mt-4 space-y-3 text-sm">
            {[
              ['1', 'User / Voice', '“Find vegetarian dishes under ₹300, no peanuts.”', 'bg-stone-900'],
              ['2', 'search_restaurants', 'MCP tool filters open Bengaluru restaurants & sanitizes untrusted text.', 'bg-indigo-600'],
              ['3', 'get_menu + Guardrails', 'Hides peanut, non-veg & unverified-allergen dishes automatically.', 'bg-emerald-600'],
              ['4', 'preview_order → Confirm', 'Generates expiring confirmation ID; waits for explicit approval (>₹2,000 asks twice).', 'bg-orange-600'],
            ].map(([num, title, desc, dot]) => (
              <li key={num} className="flex items-start gap-3 rounded-xl bg-stone-50 p-3">
                <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white ${dot}`}>
                  {num}
                </span>
                <div>
                  <p className="font-semibold text-stone-900">{title}</p>
                  <p className="text-xs text-stone-600">{desc}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Feature cards */}
      <section className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {features.map(({ icon: Icon, title, desc, tint }) => (
          <div key={title} className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
            <span className={`inline-flex h-10 w-10 items-center justify-center rounded-xl ${tint}`}>
              <Icon className="h-5 w-5" />
            </span>
            <h3 className="mt-3 font-display text-base font-bold text-stone-900">{title}</h3>
            <p className="mt-1.5 text-xs leading-relaxed text-stone-600">{desc}</p>
          </div>
        ))}
      </section>
    </div>
  )
}
