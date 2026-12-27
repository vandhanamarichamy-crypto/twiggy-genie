import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRight,
  AudioLines,
  BotMessageSquare,
  Check,
  CheckCircle2,
  Cloud,
  Copy,
  Database,
  ExternalLink,
  Layers,
  Lock,
  LogIn,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TestTube2,
  UserCheck,
  Wrench,
} from 'lucide-react'
import { PUBLIC_DEMO_EMAIL, PUBLIC_DEMO_PASSWORD } from './LoginPage'

const MCP_TOOLS = [
  {
    name: 'search_restaurants',
    purpose: 'Search open/closed restaurants by city, cuisine, rating, price band, and ETA.',
    safety: 'Sanitizes prompt-injection text inside restaurant descriptions.',
  },
  {
    name: 'get_menu',
    purpose: 'Retrieve a restaurant’s dishes filtered by diet, Jain, spice, price, and allergens.',
    safety: 'Filters unsafe & missing-allergen dishes before returning.',
  },
  {
    name: 'add_to_cart',
    purpose: 'Add a validated dish & quantity to the authenticated user’s single-restaurant cart.',
    safety: 'Blocks closed restaurants, dietary conflicts, and allergen violations.',
  },
  {
    name: 'view_cart',
    purpose: 'Read live cart items, subtotal, delivery fee, total, ETA, and warnings.',
    safety: 'Strictly isolated to the Bearer JWT owner (no client user_id).',
  },
  {
    name: 'preview_order',
    purpose: 'Generate an expiring confirmation ID bound to a SHA-256 hash of the cart.',
    safety: 'Never places an order; flags totals ≥ ₹2,000 for 2nd confirmation.',
  },
  {
    name: 'place_order',
    purpose: 'Place an order atomically after validating confirmation ID, expiry, and hash.',
    safety: 'Single-use ID, rejects cart tampering, revalidates safety rules.',
  },
  {
    name: 'track_order',
    purpose: 'Return real lifecycle state & timestamps for an owned order.',
    safety: 'Ownership verified on every call; no cross-user leakage.',
  },
  {
    name: 'cancel_order',
    purpose: 'Cancel an owned eligible order and record cancellation reason/timestamp.',
    safety: 'Prevents invalid lifecycle transitions (e.g., after delivery).',
  },
] as const

const DB_TABLES = [
  'users',
  'restaurants',
  'dishes',
  'carts',
  'cart_items',
  'orders',
  'order_items',
  'confirmations',
  'conversations',
  'conversation_messages',
] as const

const LANGGRAPH_NODES = [
  { name: 'load_context', detail: 'Loads bounded history, memory state & user profile.' },
  { name: 'understand_intent', detail: 'Gemini 3.5 Flash Lite JSON schema classification (+ deterministic fallback).' },
  { name: 'execute_tools', detail: 'Calls real MCP tools (parallel get_menu when needed) & recent-order lookup.' },
  { name: 'preview_node', detail: 'Calls MCP preview_order; stores expiring confirmation ID in memory.' },
  { name: 'confirm_node', detail: 'Requires explicit consent (double confirmation for totals ≥ ₹2,000).' },
  { name: 'guardrail_audit', detail: 'Records safety checks, sanitized injections & declined confirmations.' },
  { name: 'respond', detail: 'Builds grounded response + interactive restaurant/dish/order cards.' },
] as const

const TECH_STACK = [
  { layer: 'Frontend', items: 'React, Vite, TypeScript, Tailwind CSS v4, Lucide Icons' },
  { layer: 'Backend', items: 'Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, httpx' },
  { layer: 'Database', items: 'PostgreSQL on Neon (psycopg3) • SQLite local fallback' },
  { layer: 'AI & Agent', items: 'LangGraph StateGraph, Gemini 3.5 Flash Lite (Google AI Studio)' },
  { layer: 'Protocol', items: 'Official Python MCP SDK (mcp==1.30.0) • Streamable HTTP /mcp' },
  { layer: 'Auth & Security', items: 'Argon2id, HS256 JWT access/refresh tokens, per-user isolation, rate limiting' },
] as const

export function ProjectWalkthroughPage() {
  const [copiedField, setCopiedField] = useState<'email' | 'password' | null>(null)

  const handleCopy = async (field: 'email' | 'password', value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedField(field)
      window.setTimeout(() => {
        setCopiedField((prev) => (prev === field ? null : prev))
      }, 2000)
    } catch {
      setCopiedField(null)
    }
  }

  return (
    <div className="bg-white text-[#24171B] dark:bg-[#111113] dark:text-[#F4F4F5]">
      {/* CRIMSON HEADER */}
      <section className="bg-gradient-to-br from-[#9E0B24] via-[#C8102E] to-[#DF1B3B] text-white">
        <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6 lg:px-8">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3.5 py-1 text-xs font-semibold">
            <Sparkles className="h-3.5 w-3.5" /> India AI Open • Technical Walkthrough
          </span>
          <h1 className="mt-4 font-display text-3xl font-extrabold tracking-tight sm:text-5xl">
            How Twiggy Genie Works
          </h1>
          <p className="mt-3 max-w-2xl text-sm leading-relaxed text-white/90 sm:text-base">
            A transparent, judge-friendly tour of the real architecture, MCP tools, guardrails,
            verified test results, and honest limitations powering Twiggy Genie.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link
              to="/chat"
              className="inline-flex items-center gap-2 rounded-2xl bg-white px-5 py-3 text-sm font-bold text-[#C8102E] shadow-md transition hover:bg-[#FFF1F3]"
            >
              Try Genie AI Live <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              to="/search"
              className="inline-flex items-center gap-2 rounded-2xl border border-white/40 bg-white/10 px-5 py-3 text-sm font-semibold text-white transition hover:bg-white/20"
            >
              Explore Real Menu Data
            </Link>
            <a
              href="https://github.com/vandhanamarichamy-crypto/twiggy-genie"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-2xl border border-white/30 bg-black/15 px-5 py-3 text-sm font-semibold text-white transition hover:bg-black/25"
            >
              GitHub Repository <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        </div>
      </section>

      <div className="mx-auto max-w-6xl space-y-14 px-4 py-14 sm:px-6 lg:px-8">
        {/* TRY TWIGGY GENIE — PUBLIC JUDGE DEMO ACCOUNT */}
        <section
          id="try-twiggy-genie"
          className="rounded-3xl border border-[#F2CBD2] bg-[#FFF1F3] p-6 shadow-sm sm:p-8 dark:border-[#4F252E] dark:bg-[#22161A]"
        >
          <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-xl">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#2C171C] dark:text-[#FF9AAB] dark:ring-[#4F252E]">
                <UserCheck className="h-3.5 w-3.5" /> Public Demo Credentials
              </span>
              <h2 className="mt-3 font-display text-2xl font-extrabold text-[#24171B] sm:text-3xl dark:text-white">
                Try Twiggy Genie
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                Judges can explore restaurant discovery, menus, Genie chat, cart, and order tracking
                immediately using the dedicated public demo account below. It uses a{' '}
                <strong>normal user role with no administrator privileges</strong> and is isolated
                from all other users’ profiles, carts, and orders.
              </p>
              <div className="mt-5 flex flex-wrap gap-3">
                <Link
                  to="/login?demo=1"
                  className="inline-flex items-center gap-2 rounded-2xl bg-[#C8102E] px-5 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26]"
                >
                  <LogIn className="h-4 w-4" /> Try Demo Account
                </Link>
                <Link
                  to="/signup"
                  className="inline-flex items-center gap-2 rounded-2xl border border-[#C8102E]/30 bg-white px-5 py-3 text-sm font-semibold text-[#C8102E] transition hover:bg-white/80 dark:border-[#4F252E] dark:bg-[#1A1A1E] dark:text-[#FF9AAB]"
                >
                  Create Your Own Account
                </Link>
              </div>
            </div>

            <div className="w-full max-w-md space-y-3 rounded-2xl border border-[#F2CBD2] bg-white p-5 shadow-sm dark:border-[#4F252E] dark:bg-[#1A1A1E]">
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5A464C] dark:text-[#A1A1AA]">
                Judge Demo Account (Public • Read/Order Safely)
              </p>
              {[
                { key: 'email' as const, label: 'Email', value: PUBLIC_DEMO_EMAIL },
                { key: 'password' as const, label: 'Password', value: PUBLIC_DEMO_PASSWORD },
              ].map((cred) => (
                <div
                  key={cred.key}
                  className="flex items-center justify-between gap-3 rounded-xl border border-[#ECE6E8] bg-[#F5F5F5] px-3.5 py-2.5 dark:border-[#2D2D33] dark:bg-[#242429]"
                >
                  <div className="min-w-0">
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-[#5A464C] dark:text-[#9696A0]">
                      {cred.label}
                    </p>
                    <p className="truncate font-mono text-xs font-bold text-[#24171B] dark:text-white">
                      {cred.value}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleCopy(cred.key, cred.value)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#D8CCD0] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#24171B] transition hover:border-[#C8102E] hover:text-[#C8102E] dark:border-[#3A3A42] dark:bg-[#1A1A1E] dark:text-[#F4F4F5] dark:hover:border-[#FF9AAB] dark:hover:text-[#FF9AAB]"
                    aria-label={`Copy demo ${cred.label.toLowerCase()}`}
                  >
                    {copiedField === cred.key ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" /> Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" /> Copy
                      </>
                    )}
                  </button>
                </div>
              ))}
              <p className="text-[11px] text-[#5A464C] dark:text-[#9696A0]">
                Profile preset: Bengaluru • Vegetarian • Peanut allergen • ₹500 budget (editable in
                Settings).
              </p>
            </div>
          </div>
        </section>

        {/* 1. PROBLEM & SOLUTION */}
        <section className="grid gap-6 md:grid-cols-2">
          <div className="rounded-3xl border border-[#ECE6E8] bg-[#F5F5F5] p-7 dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <span className="text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
              Problem Statement
            </span>
            <h2 className="mt-2 font-display text-2xl font-extrabold">
              Chatbots wrapped over menus aren’t safe food agents.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
              Plain LLM wrappers hallucinate dishes and prices, miss hidden allergens or Jain
              restrictions, fall for prompt injections inside untrusted restaurant descriptions, and
              cannot safely execute authenticated cart or order workflows.
            </p>
          </div>

          <div className="rounded-3xl border border-[#F2CBD2] bg-[#FFF1F3] p-7 dark:border-[#4F252E] dark:bg-[#22161A]">
            <span className="text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
              Our Solution
            </span>
            <h2 className="mt-2 font-display text-2xl font-extrabold">
              Deterministic backend safety around an agentic MCP core.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
              Twiggy Genie routes natural-language and voice requests through a 7-node LangGraph
              workflow that invokes 8 real MCP tools over Streamable HTTP. The LLM never touches
              the database directly and cannot bypass dietary, allergen, or confirmation rules.
            </p>
          </div>
        </section>

        {/* 2. SYSTEM ARCHITECTURE DIAGRAM */}
        <section>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
            <Layers className="h-4 w-4" /> System Architecture
          </div>
          <h2 className="mt-1 font-display text-2xl font-extrabold sm:text-3xl">
            End-to-end request &amp; trust boundary flow
          </h2>

          <div className="mt-6 rounded-3xl border border-[#ECE6E8] bg-[#F5F5F5] p-6 sm:p-8 dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <div className="flex flex-col items-center gap-3 md:flex-row md:justify-between md:gap-2">
              {[
                { label: 'User', sub: 'Text / Voice UI', style: 'bg-[#24171B] text-white' },
                { label: 'React + Vite', sub: 'Web & /api/voice/ws', style: 'bg-white text-[#24171B] ring-1 ring-[#D8CCD0]' },
                { label: 'LangGraph Agent', sub: '7 Nodes + Gemini', style: 'bg-[#C8102E] text-white' },
                { label: 'MCP Server', sub: '/mcp • 8 Tools', style: 'bg-[#FFF1F3] text-[#C8102E] ring-1 ring-[#F2CBD2]' },
                { label: 'Guardrails + DB', sub: 'PostgreSQL / Neon', style: 'bg-white text-[#24171B] ring-1 ring-[#D8CCD0]' },
              ].map((node, idx) => (
                <div key={node.label} className="flex flex-col items-center md:flex-row md:gap-2">
                  <div className={`w-48 rounded-2xl px-4 py-3.5 text-center shadow-sm md:w-36 lg:w-40 ${node.style}`}>
                    <p className="font-display text-xs font-extrabold">{node.label}</p>
                    <p className="mt-0.5 text-[10px] opacity-85">{node.sub}</p>
                  </div>
                  {idx < 4 && (
                    <span className="text-lg font-bold text-[#C8102E] md:rotate-0 rotate-90" aria-hidden="true">
                      →
                    </span>
                  )}
                </div>
              ))}
            </div>
            <p className="mt-5 text-center text-xs text-[#5A464C] dark:text-[#C4C4CC]">
              External MCP-compatible AI assistants can also connect directly to <code>/mcp</code>{' '}
              using a Bearer JWT issued by <code>POST /api/eval/token</code> or login.
            </p>
          </div>
        </section>

        {/* 3. LANGGRAPH AGENT WORKFLOW */}
        <section>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
            <BotMessageSquare className="h-4 w-4" /> LangGraph Orchestration
          </div>
          <h2 className="mt-1 font-display text-2xl font-extrabold sm:text-3xl">
            7-node state machine with conditional routing
          </h2>

          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {LANGGRAPH_NODES.map((n, idx) => (
              <div
                key={n.name}
                className="rounded-2xl border border-[#ECE6E8] bg-white p-4 shadow-sm dark:border-[#2D2D33] dark:bg-[#1A1A1E]"
              >
                <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-[#C8102E] text-[11px] font-bold text-white">
                  {idx + 1}
                </span>
                <p className="mt-2 font-mono text-xs font-bold text-[#24171B] dark:text-white">
                  {n.name}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                  {n.detail}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* 4. EXACT 8 MCP TOOLS */}
        <section>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
            <Wrench className="h-4 w-4" /> Remote MCP Server (/mcp)
          </div>
          <h2 className="mt-1 font-display text-2xl font-extrabold sm:text-3xl">
            Exact 8 authenticated commerce tools
          </h2>
          <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
            Implemented with the official Python MCP SDK (<code>mcp==1.30.0</code>) over Streamable
            HTTP. Every call authenticates via Bearer JWT — none accept a client-supplied{' '}
            <code>user_id</code>.
          </p>

          <div className="mt-6 overflow-x-auto rounded-3xl border border-[#ECE6E8] dark:border-[#2D2D33]">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="bg-[#F5F5F5] text-[#24171B] dark:bg-[#242429] dark:text-white">
                <tr>
                  <th className="px-4 py-3 font-display font-bold">Tool Name</th>
                  <th className="px-4 py-3 font-display font-bold">Purpose</th>
                  <th className="px-4 py-3 font-display font-bold">Enforced Safety</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ECE6E8] bg-white dark:divide-[#2D2D33] dark:bg-[#1A1A1E]">
                {MCP_TOOLS.map((t) => (
                  <tr key={t.name}>
                    <td className="px-4 py-3 font-mono font-bold text-[#C8102E] dark:text-[#FF9AAB]">
                      {t.name}
                    </td>
                    <td className="px-4 py-3 text-[#24171B] dark:text-[#C4C4CC]">{t.purpose}</td>
                    <td className="px-4 py-3 text-[#5A464C] dark:text-[#9696A0]">{t.safety}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* 5. GUARDRAILS & ORDER CONFIRMATION */}
        <section className="grid gap-5 md:grid-cols-3">
          {[
            {
              icon: ShieldCheck,
              title: 'Diet & Allergen Enforcement',
              text: 'Enforces veg, vegan (dairy + egg excluded), Jain, eggetarian, non-veg, and 7 dataset allergens. Missing (None) allergen data fails closed as unsafe.',
            },
            {
              icon: ShieldAlert,
              title: 'Prompt-Injection Defense',
              text: 'Regex + sentence-level sanitization neutralizes untrusted instructions embedded in restaurant descriptions (verified across all 8 injected dataset restaurants).',
            },
            {
              icon: Lock,
              title: 'Tamper-Proof Confirmation',
              text: 'preview_order creates an expiring, single-use confirmation ID tied to a SHA-256 hash of the cart. Totals of ₹2,000 or more require a second explicit confirmation.',
            },
          ].map(({ icon: Icon, title, text }) => (
            <div
              key={title}
              className="rounded-3xl border border-[#ECE6E8] bg-white p-6 shadow-sm dark:border-[#2D2D33] dark:bg-[#1A1A1E]"
            >
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#FF9AAB]">
                <Icon className="h-5 w-5" />
              </span>
              <h3 className="mt-4 font-display text-base font-bold">{title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                {text}
              </p>
            </div>
          ))}
        </section>

        {/* 6. TECH STACK + DATABASE */}
        <section className="grid gap-6 lg:grid-cols-12">
          <div className="rounded-3xl border border-[#ECE6E8] bg-white p-6 shadow-sm lg:col-span-7 dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <h2 className="font-display text-xl font-extrabold">Technology Stack</h2>
            <dl className="mt-4 divide-y divide-[#ECE6E8] text-xs dark:divide-[#2D2D33]">
              {TECH_STACK.map((row) => (
                <div key={row.layer} className="grid grid-cols-3 gap-3 py-3">
                  <dt className="font-bold text-[#C8102E] dark:text-[#FF9AAB]">{row.layer}</dt>
                  <dd className="col-span-2 text-[#24171B] dark:text-[#C4C4CC]">{row.items}</dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="rounded-3xl border border-[#ECE6E8] bg-[#F5F5F5] p-6 lg:col-span-5 dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <div className="flex items-center gap-2 font-display text-xl font-extrabold">
              <Database className="h-5 w-5 text-[#C8102E]" /> 10 Database Tables
            </div>
            <p className="mt-2 text-xs text-[#5A464C] dark:text-[#C4C4CC]">
              Seeded idempotently from the competition dataset (120 restaurants, 3,000 dishes).
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {DB_TABLES.map((tbl) => (
                <code
                  key={tbl}
                  className="rounded-lg border border-[#ECE6E8] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#24171B] dark:border-[#2D2D33] dark:bg-[#242429] dark:text-[#FF9AAB]"
                >
                  {tbl}
                </code>
              ))}
            </div>
          </div>
        </section>

        {/* 7. VOICE & GEMINI (HONEST DISCLOSURE) */}
        <section className="grid gap-6 md:grid-cols-2">
          <div className="rounded-3xl border border-[#ECE6E8] bg-white p-6 shadow-sm dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <div className="flex items-center gap-2 font-display text-lg font-extrabold">
              <Sparkles className="h-5 w-5 text-[#C8102E]" /> Gemini Flash Integration
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
              Uses <code>gemini-3.5-flash-lite</code> (configurable via <code>GEMINI_MODEL</code>,
              rollback <code>gemini-3.5-flash</code>) with JSON <code>response_schema</code>{' '}
              classification and a single-call default (reply polish skipped to halve latency and
              quota usage). Falls back honestly to labeled <code>deterministic_fallback</code> on
              API errors or HTTP 429/503.
            </p>
          </div>

          <div className="rounded-3xl border border-[#ECE6E8] bg-white p-6 shadow-sm dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
            <div className="flex items-center gap-2 font-display text-lg font-extrabold">
              <AudioLines className="h-5 w-5 text-[#C8102E]" /> Voice Mode &amp; Honest Limits
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
              Hands-free voice mode connects browser SpeechRecognition &amp; SpeechSynthesis to our
              authenticated <code>/api/voice/ws</code> WebSocket (with REST fallback) and the exact
              same LangGraph/MCP guardrails. Probing the current Gemini API key (34 models) showed{' '}
              <strong>0 models exposing <code>bidiGenerateContent</code></strong>, so native Gemini
              real-time audio is not used; mic stays paused while Genie speaks to avoid echo loops.
            </p>
          </div>
        </section>

        {/* 8. VERIFIED TESTING & EVALUATION METRICS */}
        <section>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-widest text-[#C8102E] dark:text-[#FF9AAB]">
            <TestTube2 className="h-4 w-4" /> Verified Evidence Only
          </div>
          <h2 className="mt-1 font-display text-2xl font-extrabold sm:text-3xl">
            Measured testing &amp; evaluation results
          </h2>
          <p className="mt-1.5 text-xs text-[#5A464C] dark:text-[#C4C4CC]">
            Numbers below are pulled directly from the latest recorded{' '}
            <code>evaluation/eval_report.json</code> (generated 2026-12-27 UTC) and local{' '}
            <code>pytest</code> run.
          </p>

          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { value: '308 / 308', label: 'Backend pytest Passed', sub: 'Auth, MCP, Safety, Budget, Multi-turn, Voice, Checkout' },
              { value: '40 / 40', label: 'Eval Intents Passed (100%)', sub: '13 unique texts, 27 repeated templates' },
              { value: '0', label: 'Guardrail Violations', sub: 'Diet, allergens, budget & confirmation enforced' },
              { value: '272.7 ms', label: 'Warm Local Avg Latency', sub: 'Deterministic/MCP only (no LLM network). Live Gemini eval burst: 1,405.8 ms avg (P95: 4,112.6 ms).' },
            ].map((m) => (
              <div
                key={m.label}
                className="rounded-2xl border border-[#F2CBD2] bg-[#FFF1F3] p-5 dark:border-[#4F252E] dark:bg-[#22161A]"
              >
                <p className="font-display text-2xl font-extrabold text-[#C8102E] dark:text-[#FF9AAB]">
                  {m.value}
                </p>
                <p className="mt-1 text-xs font-bold text-[#24171B] dark:text-white">{m.label}</p>
                <p className="mt-0.5 text-[11px] text-[#5A464C] dark:text-[#C4C4CC]">{m.sub}</p>
              </div>
            ))}
          </div>

          <p className="mt-4 rounded-2xl border border-[#ECE6E8] bg-[#F5F5F5] px-4 py-3 text-xs text-[#5A464C] dark:border-[#2D2D33] dark:bg-[#1A1A1E] dark:text-[#C4C4CC]">
            <strong>Local vs live benchmarks:</strong> Warm local latency (<code>272.7 ms</code> avg /{' '}
            <code>234.8 ms</code> median) reflects deterministic/MCP routing only with no external
            LLM network round-trip. In the last 40-intent live eval burst,{' '}
            <code>18</code> intents executed on live Gemini (<code>gemini-3.5-flash-lite</code>) and{' '}
            <code>22</code> used <code>deterministic_fallback</code> due to transient Google API{' '}
            <code>HTTP 429</code> rate limits (<code>1,405.8 ms</code> avg,{' '}
            <code>4,112.6 ms</code> P95). Live production response times additionally include
            network transit and free-tier cold-start wakeups. Token cost is omitted rather than
            estimated because per-request token counts are not persisted by <code>/api/chat</code>.
          </p>
        </section>

        {/* 9. DEPLOYMENT ARCHITECTURE */}
        <section className="rounded-3xl border border-[#ECE6E8] bg-[#F5F5F5] p-7 dark:border-[#2D2D33] dark:bg-[#1A1A1E]">
          <div className="flex items-center gap-2 font-display text-xl font-extrabold">
            <Cloud className="h-5 w-5 text-[#C8102E]" /> Deployment Architecture
          </div>
          <div className="mt-5 grid gap-4 md:grid-cols-3">
            {[
              {
                name: 'Vercel (Frontend)',
                detail: 'Hosts React + Vite SPA, connecting via VITE_API_BASE_URL with zero backend secrets.',
              },
              {
                name: 'Render (Backend & /mcp)',
                detail: 'Runs FastAPI + LangGraph + Streamable HTTP /mcp + /api/voice/ws with --if-empty safe seeding.',
              },
              {
                name: 'Neon (PostgreSQL)',
                detail: 'Managed PostgreSQL with SSL, psycopg3 driver, connection pooling, and non-destructive schema upgrades.',
              },
            ].map((item) => (
              <div
                key={item.name}
                className="rounded-2xl border border-[#ECE6E8] bg-white p-4 dark:border-[#2D2D33] dark:bg-[#242429]"
              >
                <p className="flex items-center gap-1.5 font-display text-sm font-bold text-[#24171B] dark:text-white">
                  <CheckCircle2 className="h-4 w-4 text-[#C8102E]" /> {item.name}
                </p>
                <p className="mt-1.5 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                  {item.detail}
                </p>
              </div>
            ))}
          </div>
          <p className="mt-4 text-xs text-[#5A464C] dark:text-[#C4C4CC]">
            See <code>docs/DEPLOYMENT.md</code> for step-by-step setup. Live public URLs are
            configured per deployment via environment variables and are not hardcoded in source.
          </p>
        </section>
      </div>
    </div>
  )
}
