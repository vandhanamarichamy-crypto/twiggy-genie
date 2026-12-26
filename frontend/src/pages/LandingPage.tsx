import { Link } from 'react-router-dom'
import {
  ArrowRight,
  AudioLines,
  BotMessageSquare,
  CheckCircle2,
  MapPin,
  Search,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Wrench,
} from 'lucide-react'
import heroFeast from '../assets/hero-feast.jpg'
import onboardSouth from '../assets/onboard-south.jpg'
import onboardSpices from '../assets/onboard-spices.jpg'
import { useAuth } from '../context/AuthContext'

export function LandingPage() {
  const { user } = useAuth()

  const features = [
    {
      icon: BotMessageSquare,
      title: 'Agentic AI Chat',
      desc: 'Search dishes, edit carts naturally, and track recent orders with real multi-turn memory.',
    },
    {
      icon: AudioLines,
      title: 'Hands-Free Voice Mode',
      desc: 'Speak naturally with a full-screen voice orb, auto pause detection, and spoken replies.',
    },
    {
      icon: ShieldCheck,
      title: 'Strict Food Safety',
      desc: 'Veg, Vegan, Jain, Eggetarian & 7 allergen rules enforced server-side on every order.',
    },
    {
      icon: Wrench,
      title: 'Official MCP Tools',
      desc: '8 authenticated commerce tools exposed via Streamable HTTP with zero hallucinated dishes.',
    },
  ]

  const showcaseCards = [
    {
      img: onboardSouth,
      label: 'South Indian & Tiffins',
      title: 'Idli, Dosa & More',
      desc: 'Real spelling-aware dish search matching “idly” to authentic Idli Sambar menus.',
      to: '/search?q=dosa',
    },
    {
      img: onboardSpices,
      label: 'Biryani & North Indian',
      title: 'Bold Regional Flavours',
      desc: 'Filter open kitchens by spice level, rating, budget, and dietary compatibility.',
      to: '/search?q=biryani',
    },
    {
      img: heroFeast,
      label: 'Street Food & Bowls',
      title: 'Order Safely by Voice',
      desc: 'Ask for “two plates of pani puri” and confirm explicitly before anything is placed.',
      to: user ? '/chat' : '/signup',
    },
  ]

  return (
    <div className="bg-white text-[#24171B] dark:bg-[#111113] dark:text-[#F4F4F5]">
      {/* CRIMSON HERO SECTION */}
      <section className="relative overflow-hidden bg-gradient-to-br from-[#9E0B24] via-[#C8102E] to-[#DF1B3B] text-white">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-white/10 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-24 left-12 h-72 w-72 rounded-full bg-black/15 blur-3xl"
        />

        <div className="relative mx-auto grid max-w-7xl items-center gap-10 px-4 py-14 sm:px-6 md:py-20 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-6">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3.5 py-1 text-xs font-semibold text-white backdrop-blur-sm">
              <Sparkles className="h-3.5 w-3.5" /> Agentic AI Food Ordering
            </span>

            <h1 className="mt-5 font-display text-4xl font-extrabold leading-[1.08] tracking-tight text-white sm:text-5xl lg:text-[3.4rem]">
              Great food, ordered safely by AI.
            </h1>

            <p className="mt-4 max-w-xl text-base leading-relaxed text-white/90">
              Discover 120 real restaurants and 3,000 dishes across 6 Indian cities — by tap, chat,
              or voice — with strict dietary and allergen protection built into every step.
            </p>

            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                to={user ? '/home' : '/signup'}
                className="inline-flex items-center gap-2 rounded-2xl bg-white px-6 py-3.5 text-sm font-bold text-[#C8102E] shadow-lg transition hover:-translate-y-0.5 hover:bg-[#FFF1F3]"
              >
                {user ? 'Start Ordering' : 'Start Ordering'}
                <ArrowRight className="h-4 w-4" />
              </Link>
              <Link
                to="/project-walkthrough"
                className="inline-flex items-center gap-2 rounded-2xl border border-white/40 bg-white/10 px-6 py-3.5 text-sm font-semibold text-white backdrop-blur-sm transition hover:bg-white/20"
              >
                How It Works
              </Link>
            </div>

            <div className="mt-8 flex flex-wrap gap-x-5 gap-y-2 text-xs font-medium text-white/90">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4 text-white" /> 120 Restaurants
              </span>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4 text-white" /> 3,000 Real Dishes
              </span>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4 text-white" /> 6 Indian Cities
              </span>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="relative overflow-hidden rounded-[2rem] border border-white/20 bg-white/10 shadow-2xl">
              <img
                src={heroFeast}
                alt="Curated spread of masala dosa, pani puri, paneer tikka, and saffron rice"
                className="aspect-[4/3] w-full object-cover transition duration-500 hover:scale-[1.02]"
              />
              <div className="absolute bottom-4 left-4 right-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-white/95 px-4 py-3 text-xs text-[#24171B] shadow-lg backdrop-blur-md dark:bg-[#1A1A1E]/95 dark:text-white">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#C8102E] text-white">
                    <ShieldCheck className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="font-display font-bold">Dietary &amp; Allergen Guardrails</p>
                    <p className="text-[11px] text-[#5A464C] dark:text-[#C4C4CC]">
                      Explicit confirmation required before every order
                    </p>
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full bg-[#FFF1F3] px-2.5 py-1 text-[10px] font-bold text-[#C8102E] dark:bg-[#2C171C] dark:text-[#FF9AAB]">
                  <MapPin className="h-3 w-3" /> 6 Cities
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* CORE VALUE STRIP (WHITE BACKGROUND) */}
      <section className="mx-auto max-w-7xl px-4 py-14 sm:px-6 lg:px-8">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {features.map(({ icon: Icon, title, desc }) => (
            <div
              key={title}
              className="group rounded-2xl border border-[#ECE6E8] bg-white p-5 transition hover:-translate-y-0.5 hover:border-[#C8102E]/35 hover:shadow-md dark:border-[#2D2D33] dark:bg-[#1A1A1E]"
            >
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-[#FFF1F3] text-[#C8102E] transition group-hover:bg-[#C8102E] group-hover:text-white dark:bg-[#2C171C] dark:text-[#FF9AAB]">
                <Icon className="h-5 w-5" />
              </span>
              <h2 className="mt-4 font-display text-base font-bold text-[#24171B] dark:text-white">
                {title}
              </h2>
              <p className="mt-1.5 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                {desc}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* EDITORIAL FOOD SHOWCASE (SOFT NEUTRAL BAND) */}
      <section className="bg-[#F5F5F5] py-14 dark:bg-[#16161A]">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="font-display text-2xl font-extrabold tracking-tight text-[#24171B] sm:text-3xl dark:text-white">
                Real food. Smarter discovery.
              </h2>
              <p className="mt-1.5 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                Explore authentic menus filtered instantly for your diet, allergies, and budget.
              </p>
            </div>
            <Link
              to="/search"
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-4 py-2 text-xs font-bold text-[#C8102E] shadow-sm ring-1 ring-[#ECE6E8] transition hover:bg-[#FFF1F3] dark:bg-[#1A1A1E] dark:text-[#FF9AAB] dark:ring-[#2D2D33]"
            >
              <Search className="h-3.5 w-3.5" /> Browse All Restaurants
            </Link>
          </div>

          <div className="mt-8 grid gap-5 md:grid-cols-3">
            {showcaseCards.map(({ img, label, title, desc, to }) => (
              <Link
                key={title}
                to={to}
                className="group overflow-hidden rounded-3xl border border-[#ECE6E8] bg-white shadow-sm transition hover:-translate-y-1 hover:shadow-lg dark:border-[#2D2D33] dark:bg-[#1A1A1E]"
              >
                <div className="relative h-48 overflow-hidden bg-[#FFF1F3]">
                  <img
                    src={img}
                    alt={title}
                    className="h-full w-full object-cover transition duration-500 group-hover:scale-105"
                  />
                </div>
                <div className="p-5">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[#C8102E] dark:text-[#FF9AAB]">
                    {label}
                  </span>
                  <h3 className="mt-1 font-display text-lg font-bold text-[#24171B] dark:text-white">
                    {title}
                  </h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#5A464C] dark:text-[#C4C4CC]">
                    {desc}
                  </p>
                </div>
              </Link>
            ))}
          </div>
        </div>
      </section>

      {/* CONCISE FINAL CTA */}
      <section className="mx-auto max-w-5xl px-4 py-14 sm:px-6 lg:px-8">
        <div className="flex flex-col items-center justify-between gap-6 rounded-3xl bg-[#FFF1F3] px-7 py-10 text-center ring-1 ring-[#F2CBD2] sm:flex-row sm:text-left dark:bg-[#22161A] dark:ring-[#4F252E]">
          <div>
            <h2 className="font-display text-2xl font-extrabold text-[#24171B] sm:text-3xl dark:text-white">
              Ready to order with Twiggy Genie?
            </h2>
            <p className="mt-1.5 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
              Sign up in seconds with just your email and password, or explore how the system works.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap justify-center gap-3">
            <Link
              to={user ? '/home' : '/signup'}
              className="inline-flex items-center gap-2 rounded-2xl bg-[#C8102E] px-6 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#A30D26]"
            >
              <ShoppingBag className="h-4 w-4" />
              {user ? 'Open Discover' : 'Get Started'}
            </Link>
            <Link
              to="/project-walkthrough"
              className="inline-flex items-center gap-1.5 rounded-2xl border border-[#C8102E]/30 bg-white px-5 py-3 text-sm font-semibold text-[#C8102E] transition hover:bg-white/80 dark:bg-[#1A1A1E] dark:text-[#FF9AAB]"
            >
              How It Works
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}
