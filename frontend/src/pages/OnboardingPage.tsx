import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Compass,
  Heart,
  Home,
  Leaf,
  Loader2,
  MapPin,
  Moon,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  Utensils,
  Wallet,
} from 'lucide-react'
import heroFeast from '../assets/hero-feast.jpg'
import onboardSouth from '../assets/onboard-south.jpg'
import onboardSpices from '../assets/onboard-spices.jpg'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'
import { api } from '../services/api'
import {
  ALLERGEN_OPTIONS,
  DIET_OPTIONS,
  SUPPORTED_CITIES,
  SUPPORTED_CUISINES,
  type DietChoice,
} from '../types/api'

const TOTAL_STEPS = 7

// Real top dish names from Twiggy Genie's 3,000-dish dataset.
const DISH_SUGGESTIONS = [
  'Masala Dosa',
  'Mysore Masala Dosa',
  'Veg Dum Biryani',
  'Paneer Biryani',
  'Hyderabadi Chicken Biryani',
  'Sprouts Chaat',
  'Millet Khichdi',
  'Paneer Tikka Salad',
  'Veg Manchurian',
  'Rava Upma',
  'Veg Thali',
  'Quinoa Salad',
  'Gulab Jamun',
  'Rasmalai',
] as const

const BUDGET_PRESETS = [
  { label: '₹250', value: '250', hint: 'Quick solo meal' },
  { label: '₹400', value: '400', hint: 'Everyday comfort' },
  { label: '₹600', value: '600', hint: 'Generous spread' },
  { label: '₹1,000', value: '1000', hint: 'Feast or sharing' },
  { label: 'No limit', value: '', hint: 'Show everything safe' },
] as const

const CITY_HINTS: Record<string, string> = {
  Bengaluru: 'South Indian classics, cafes & street favourites',
  Mumbai: 'Coastal plates, chaat & late-night bites',
  Delhi: 'North Indian gravies, tandoor & street food',
  Hyderabad: 'Fragrant biryanis & rich regional kitchens',
  Pune: 'Homestyle comfort, chaat & healthy bowls',
  Chennai: 'Traditional tiffins, dosas & seafood',
}

interface StepVisualMeta {
  image: string
  alt: string
  eyebrow: string
  caption: string
  icon: typeof MapPin
}

const STEP_VISUALS: StepVisualMeta[] = [
  {
    image: heroFeast,
    alt: 'Editorial spread of masala dosa, pani puri, paneer tikka, and saffron rice',
    eyebrow: 'Step 1 of 7 • Location',
    caption: 'Real restaurants & live availability tailored to your city.',
    icon: MapPin,
  },
  {
    image: onboardSouth,
    alt: 'Minimalist ceramic bowl of South Indian idlis and medu vada with chutneys',
    eyebrow: 'Step 2 of 7 • Diet',
    caption: 'Enforced strictly in the backend — never guessed by the AI.',
    icon: Leaf,
  },
  {
    image: onboardSpices,
    alt: 'Aromatic whole Indian spices beside bowls of saffron biryani and paneer tikka',
    eyebrow: 'Step 3 of 7 • Allergen Safety',
    caption: 'Missing allergen info is treated as unsafe until verified.',
    icon: ShieldAlert,
  },
  {
    image: heroFeast,
    alt: 'Curated spread of modern Indian cuisines',
    eyebrow: 'Step 4 of 7 • Cuisines',
    caption: 'Choose the flavours Genie should prioritise first.',
    icon: Utensils,
  },
  {
    image: onboardSouth,
    alt: 'Steamed idlis, golden vada, and vibrant chutneys on cream linen',
    eyebrow: 'Step 5 of 7 • Cravings',
    caption: 'Pick from real dataset dishes or type your own favourites.',
    icon: Heart,
  },
  {
    image: onboardSpices,
    alt: 'Steaming saffron biryani and creamy paneer tikka bowls',
    eyebrow: 'Step 6 of 7 • Budget',
    caption: 'Orders of ₹2,000 or more always ask for extra explicit confirmation.',
    icon: Wallet,
  },
  {
    image: heroFeast,
    alt: 'Refined Indian dining spread on warm linen table',
    eyebrow: 'Step 7 of 7 • Delivery',
    caption: 'Optional now — update address or GPS anytime in Settings.',
    icon: Home,
  },
]

const CITY_DEFAULT_STATE: Record<string, string> = {
  Bengaluru: 'Karnataka',
  Mumbai: 'Maharashtra',
  Delhi: 'Delhi',
  Hyderabad: 'Telangana',
  Pune: 'Maharashtra',
  Chennai: 'Tamil Nadu',
}

const INDIAN_PIN_RE = /^[1-9]\d{5}$/

interface StructuredAddress {
  doorNo: string
  addressLine1: string
  addressLine2: string
  landmark: string
  state: string
  pinCode: string
  stateEdited: boolean
}

function formatStructuredAddress(addr: StructuredAddress, cityName: string): string {
  const main = [addr.doorNo.trim(), addr.addressLine1.trim(), addr.addressLine2.trim()]
    .filter(Boolean)
    .join(', ')
  const landmarkPart = addr.landmark.trim() ? `Landmark: ${addr.landmark.trim()}` : ''
  const region = [cityName.trim(), addr.state.trim()].filter(Boolean).join(', ')
  const withPin = addr.pinCode.trim() ? `${region} - ${addr.pinCode.trim()}` : region
  return [main, landmarkPart, withPin].filter(Boolean).join(', ')
}

interface DraftState {
  step: number
  city: string
  diet: DietChoice
  allergens: string[]
  cuisines: string[]
  favDishes: string
  budget: string
  address: string
  structuredAddress?: Partial<StructuredAddress>
}

function draftKey(userId?: string): string {
  return `twiggy_genie_onboarding_draft_${userId || 'anon'}`
}

export function OnboardingPage() {
  const { user, setUser } = useAuth()
  const { theme, toggleTheme } = useTheme()
  const navigate = useNavigate()

  const prefs = user?.food_preferences || {}
  const savedDetails =
    prefs.delivery_address_details && typeof prefs.delivery_address_details === 'object'
      ? (prefs.delivery_address_details as Record<string, unknown>)
      : null

  const initialDraft = useMemo<DraftState>(() => {
    const baseCity = user?.city || 'Bengaluru'
    const base: DraftState = {
      step: 0,
      city: baseCity,
      diet: user?.is_vegan ? 'vegan' : user?.diet || 'veg',
      allergens: Array.isArray(user?.allergens) ? user.allergens : [],
      cuisines: Array.isArray(prefs.preferred_cuisines)
        ? (prefs.preferred_cuisines as string[])
        : [],
      favDishes: Array.isArray(prefs.favorite_dishes)
        ? (prefs.favorite_dishes as string[]).join(', ')
        : '',
      budget:
        user?.default_budget !== null && user?.default_budget !== undefined
          ? String(user.default_budget)
          : '',
      address: user?.delivery_address || '',
      structuredAddress: {
        doorNo: typeof savedDetails?.door_no === 'string' ? savedDetails.door_no : '',
        addressLine1:
          typeof savedDetails?.address_line_1 === 'string' ? savedDetails.address_line_1 : '',
        addressLine2:
          typeof savedDetails?.address_line_2 === 'string' ? savedDetails.address_line_2 : '',
        landmark: typeof savedDetails?.landmark === 'string' ? savedDetails.landmark : '',
        state:
          typeof savedDetails?.state === 'string' && savedDetails.state
            ? savedDetails.state
            : CITY_DEFAULT_STATE[baseCity] || '',
        pinCode: typeof savedDetails?.pin_code === 'string' ? savedDetails.pin_code : '',
        stateEdited: Boolean(savedDetails?.state),
      },
    }
    try {
      const raw = window.sessionStorage.getItem(draftKey(user?.id))
      if (!raw) return base
      const parsed = JSON.parse(raw) as Partial<DraftState>
      return {
        ...base,
        ...parsed,
        structuredAddress: {
          ...base.structuredAddress,
          ...(parsed.structuredAddress || {}),
        },
        step:
          typeof parsed.step === 'number' && parsed.step >= 0 && parsed.step < TOTAL_STEPS
            ? parsed.step
            : 0,
      }
    } catch {
      return base
    }
  }, [user?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const [step, setStep] = useState(initialDraft.step)
  const [direction, setDirection] = useState<'next' | 'back'>('next')
  const [completed, setCompleted] = useState(false)

  const [city, setCity] = useState(initialDraft.city)
  const [diet, setDiet] = useState<DietChoice>(initialDraft.diet)
  const [allergens, setAllergens] = useState<string[]>(initialDraft.allergens)
  const [cuisines, setCuisines] = useState<string[]>(initialDraft.cuisines)
  const [favDishes, setFavDishes] = useState(initialDraft.favDishes)
  const [budget, setBudget] = useState(initialDraft.budget)
  const [address, setAddress] = useState(initialDraft.address)
  const [structuredAddr, setStructuredAddr] = useState<StructuredAddress>({
    doorNo: initialDraft.structuredAddress?.doorNo || '',
    addressLine1: initialDraft.structuredAddress?.addressLine1 || '',
    addressLine2: initialDraft.structuredAddress?.addressLine2 || '',
    landmark: initialDraft.structuredAddress?.landmark || '',
    state:
      initialDraft.structuredAddress?.state || CITY_DEFAULT_STATE[initialDraft.city] || '',
    pinCode: initialDraft.structuredAddress?.pinCode || '',
    stateEdited: Boolean(initialDraft.structuredAddress?.stateEdited),
  })
  const [addressErrors, setAddressErrors] = useState<Record<string, string>>({})

  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Keep State synced to Step 1 City unless the user manually edited State.
  useEffect(() => {
    if (!structuredAddr.stateEdited) {
      const mapped = CITY_DEFAULT_STATE[city] || ''
      if (mapped && structuredAddr.state !== mapped) {
        setStructuredAddr((prev) => ({ ...prev, state: mapped }))
      }
    }
  }, [city, structuredAddr.state, structuredAddr.stateEdited])

  // Persist in-progress answers in sessionStorage so accidental refreshes preserve progress.
  useEffect(() => {
    if (completed) return
    try {
      const snapshot: DraftState = {
        step,
        city,
        diet,
        allergens,
        cuisines,
        favDishes,
        budget,
        address,
        structuredAddress: structuredAddr,
      }
      window.sessionStorage.setItem(draftKey(user?.id), JSON.stringify(snapshot))
    } catch {
      // Ignore storage errors.
    }
  }, [
    step,
    city,
    diet,
    allergens,
    cuisines,
    favDishes,
    budget,
    address,
    structuredAddr,
    completed,
    user?.id,
  ])

  const clearDraft = () => {
    try {
      window.sessionStorage.removeItem(draftKey(user?.id))
    } catch {
      // Ignore storage errors.
    }
  }

  const parsedFavDishes = useMemo(
    () =>
      favDishes
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 15),
    [favDishes],
  )

  const toggleMulti = (
    val: string,
    list: string[],
    setter: React.Dispatch<React.SetStateAction<string[]>>,
  ) => {
    setter(list.includes(val) ? list.filter((i) => i !== val) : [...list, val])
  }

  const toggleSuggestedDish = (dishName: string) => {
    const existing = parsedFavDishes
    const matchIdx = existing.findIndex((d) => d.toLowerCase() === dishName.toLowerCase())
    if (matchIdx >= 0) {
      setFavDishes(existing.filter((_, i) => i !== matchIdx).join(', '))
    } else {
      setFavDishes([...existing, dishName].join(', '))
    }
  }

  const hasAnyStructuredInput = (a: StructuredAddress): boolean =>
    Boolean(
      a.doorNo.trim() ||
        a.addressLine1.trim() ||
        a.addressLine2.trim() ||
        a.landmark.trim() ||
        a.pinCode.trim(),
    )

  const validateStructuredAddress = (a: StructuredAddress): Record<string, string> => {
    const errs: Record<string, string> = {}
    if (!a.doorNo.trim()) errs.doorNo = 'Door / Flat Number is required.'
    if (!a.addressLine1.trim()) errs.addressLine1 = 'Address Line 1 is required.'
    if (!a.state.trim()) errs.state = 'State is required.'
    if (!INDIAN_PIN_RE.test(a.pinCode.trim())) {
      errs.pinCode = 'Enter a valid 6-digit Indian PIN code (e.g., 560038).'
    }
    return errs
  }

  const persistPreferences = async (
    markComplete: boolean,
    { skipAddress = false }: { skipAddress?: boolean } = {},
  ) => {
    const budgetNum = budget.trim() ? Number(budget) : null
    if (budgetNum !== null && (!Number.isFinite(budgetNum) || budgetNum < 0 || budgetNum > 100000)) {
      throw new Error('Please enter a valid budget between ₹0 and ₹1,00,000.')
    }

    const updatedPrefs: Record<string, unknown> = {
      ...prefs,
      vegan: diet === 'vegan',
      preferred_cuisines: cuisines,
      favorite_dishes: parsedFavDishes,
    }

    // Never store city alone as a complete delivery address; preserve legacy saved address if skipped.
    let finalDeliveryAddress: string | null = null
    if (!skipAddress && hasAnyStructuredInput(structuredAddr)) {
      finalDeliveryAddress = formatStructuredAddress(structuredAddr, city)
      updatedPrefs.delivery_address_details = {
        door_no: structuredAddr.doorNo.trim(),
        address_line_1: structuredAddr.addressLine1.trim(),
        address_line_2: structuredAddr.addressLine2.trim() || null,
        landmark: structuredAddr.landmark.trim() || null,
        city,
        state: structuredAddr.state.trim(),
        pin_code: structuredAddr.pinCode.trim(),
      }
    } else if (address.trim() && address.trim().toLowerCase() !== city.trim().toLowerCase()) {
      // Preserve an existing legacy plain-text address when user didn't replace it.
      finalDeliveryAddress = address.trim()
    } else {
      delete updatedPrefs.delivery_address_details
    }

    const updated = await api.updateProfile({
      city,
      delivery_address: finalDeliveryAddress,
      diet: diet === 'vegan' ? 'veg' : diet,
      is_vegan: diet === 'vegan',
      allergens,
      default_budget: budgetNum,
      food_preferences: updatedPrefs,
      onboarding_completed: markComplete,
    })
    setAddress(finalDeliveryAddress || '')
    setUser(updated)
    return updated
  }

  const goBack = () => {
    if (step === 0 || saving) return
    setError(null)
    setAddressErrors({})
    setDirection('back')
    setStep((prev) => Math.max(0, prev - 1))
  }

  const goToCityStep = () => {
    if (saving) return
    setError(null)
    setAddressErrors({})
    setDirection('back')
    setStep(0)
  }

  const goNext = async () => {
    if (saving) return
    setError(null)

    if (step < TOTAL_STEPS - 1) {
      if (step === 5 && budget.trim()) {
        const val = Number(budget)
        if (!Number.isFinite(val) || val < 0 || val > 100000) {
          setError('Please enter a valid budget between ₹0 and ₹1,00,000.')
          return
        }
      }
      setDirection('next')
      setStep((prev) => prev + 1)
      return
    }

    // Step 7: if the user entered any address field, strictly validate all required structured fields.
    if (hasAnyStructuredInput(structuredAddr)) {
      const fieldErrors = validateStructuredAddress(structuredAddr)
      if (Object.keys(fieldErrors).length > 0) {
        setAddressErrors(fieldErrors)
        setError('Please complete the required delivery address fields, or tap Skip to add it later.')
        return
      }
    }
    setAddressErrors({})

    // Final step -> save all answers to backend and display Completion screen.
    setSaving(true)
    try {
      await persistPreferences(true, { skipAddress: false })
      clearDraft()
      setCompleted(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your preferences.')
    } finally {
      setSaving(false)
    }
  }

  const handleSkipStep = async () => {
    if (saving) return
    setError(null)
    setAddressErrors({})
    if (step === 2) setAllergens([])
    if (step === 3) setCuisines([])
    if (step === 4) setFavDishes('')
    if (step === 5) setBudget('')
    if (step === 6) {
      setStructuredAddr({
        doorNo: '',
        addressLine1: '',
        addressLine2: '',
        landmark: '',
        state: CITY_DEFAULT_STATE[city] || '',
        pinCode: '',
        stateEdited: false,
      })
    }

    if (step < TOTAL_STEPS - 1) {
      setDirection('next')
      setStep((prev) => prev + 1)
      return
    }

    setSaving(true)
    try {
      await persistPreferences(true, { skipAddress: true })
      clearDraft()
      setCompleted(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not finish onboarding.')
    } finally {
      setSaving(false)
    }
  }

  const handleSkipAll = async () => {
    if (saving) return
    setSaving(true)
    setError(null)
    try {
      // Only marks onboarding complete without overwriting existing saved preferences!
      const updated = await api.updateProfile({ onboarding_completed: true })
      setUser(updated)
      clearDraft()
      navigate('/discover', { replace: true })
    } catch {
      navigate('/discover', { replace: true })
    } finally {
      setSaving(false)
    }
  }

  const progressPct = completed ? 100 : ((step + 1) / TOTAL_STEPS) * 100
  const currentVisual = STEP_VISUALS[step] || STEP_VISUALS[0]
  const VisualIcon = currentVisual.icon
  const stepCanSkip = step >= 2 // City (1) & Diet (2) are core; Allergies..Address can be skipped.
  const animClass = direction === 'next' ? 'tg-step-next' : 'tg-step-back'

  // =========================================================================
  // COMPLETION SCREEN
  // =========================================================================
  if (completed) {
    const dietLabel = DIET_OPTIONS.find((d) => d.value === diet)?.label || 'Vegetarian'
    return (
      <div className="relative flex min-h-[100dvh] w-full flex-col overflow-x-hidden bg-[var(--tg-bg)] text-[var(--tg-text)]">
        {/* Subtle floating ambient accents */}
        <div
          aria-hidden="true"
          className="tg-float-slow pointer-events-none fixed -right-24 -top-24 h-80 w-80 rounded-full bg-[#FFF1F3]/60 blur-3xl dark:bg-[#C8102E]/25"
        />
        <div
          aria-hidden="true"
          className="tg-float-delayed pointer-events-none fixed -bottom-28 -left-24 h-80 w-80 rounded-full bg-[#C8102E]/20 blur-3xl dark:bg-[#C8102E]/15"
        />

        <div className="tg-safe-top tg-safe-bottom relative z-10 mx-auto flex w-full max-w-5xl flex-1 items-center px-5 py-10 sm:px-8">
          <div className="grid w-full items-center gap-10 lg:grid-cols-12">
            <div className="tg-step-next lg:col-span-7">
              <div className="inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-[#C8102E] text-white shadow-lg dark:bg-[#C8102E]">
                <CheckCircle2 className="h-7 w-7" />
              </div>

              <h1 className="mt-6 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-5xl dark:text-[#F4F4F5]">
                Your taste profile is ready.
              </h1>
              <p className="mt-3 max-w-lg text-sm leading-relaxed text-[#5A464C] sm:text-base dark:text-[#C4C4CC]">
                Twiggy Genie will apply these preferences across every recommendation, menu filter,
                and cart safety check. You can adjust them anytime in Profile &amp; Settings.
              </p>

              {/* Saved summary */}
              <div className="mt-7 grid gap-2.5 sm:grid-cols-2">
                {[
                  ['City', city],
                  ['Diet', dietLabel],
                  [
                    'Allergies excluded',
                    allergens.length > 0
                      ? allergens.map((a) => a.replace('_', ' ')).join(', ')
                      : 'None selected',
                  ],
                  ['Budget', budget.trim() ? `Up to ₹${budget}` : 'No limit'],
                  [
                    'Preferred cuisines',
                    cuisines.length > 0 ? cuisines.join(', ') : 'All cuisines',
                  ],
                  [
                    'Delivery address',
                    address.trim() ? address.trim() : 'City-level estimate (add later)',
                  ],
                ].map(([label, val]) => (
                  <div
                    key={label}
                    className="rounded-2xl border border-[var(--tg-border)] bg-[var(--tg-surface)] px-4 py-3"
                  >
                    <p className="text-[10px] font-bold uppercase tracking-wider text-[#C8102E]">
                      {label}
                    </p>
                    <p className="mt-0.5 truncate text-xs font-semibold text-[#24171B] sm:text-sm dark:text-[#F4F4F5]">
                      {val}
                    </p>
                  </div>
                ))}
              </div>

              <div className="mt-8 flex flex-wrap gap-3">
                <button
                  type="button"
                  onClick={() => navigate('/discover', { replace: true })}
                  className="inline-flex items-center gap-2 rounded-2xl bg-[#C8102E] px-7 py-3.5 text-sm font-bold text-white shadow-md transition hover:bg-[#A30D26] dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
                >
                  <Compass className="h-4 w-4" /> Explore Discover
                  <ArrowRight className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => navigate('/chat', { replace: true })}
                  className="inline-flex items-center gap-2 rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-6 py-3.5 text-sm font-semibold text-[#24171B] transition hover:bg-[#FFF1F3] dark:text-[#F0F0F3] dark:hover:bg-[#28282F]"
                >
                  <Sparkles className="h-4 w-4 text-[#C8102E] dark:text-[#C8102E]" /> Chat with Genie
                </button>
              </div>
            </div>

            <div className="hidden lg:col-span-5 lg:block">
              <div className="tg-photo-settle relative overflow-hidden rounded-[2rem] border border-[var(--tg-border)] shadow-2xl">
                <img
                  src={heroFeast}
                  alt="Gourmet spread of curated Indian dishes"
                  className="aspect-[4/5] w-full object-cover"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-[#24171B]/65 via-transparent to-transparent" />
                <div className="absolute bottom-5 left-5 right-5 text-[#FFFFFF]">
                  <p className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-[11px] font-semibold backdrop-blur-md">
                    <ShieldCheck className="h-3.5 w-3.5" /> Guardrails Active
                  </p>
                  <p className="mt-2 font-display text-lg font-bold">
                    Personalised discovery in {city}.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    )
  }

  // =========================================================================
  // GUIDED 7-STEP FULL-SCREEN FLOW (ONE QUESTION AT A TIME)
  // =========================================================================
  return (
    <div className="relative flex min-h-[100dvh] w-full overflow-x-hidden bg-[var(--tg-bg)] text-[var(--tg-text)]">
      {/* Subtle ambient background accents (calm, refined, non-cartoon) */}
      <div
        aria-hidden="true"
        className="tg-float-slow pointer-events-none fixed -left-24 top-1/3 h-64 w-64 rounded-full bg-[#FFF1F3]/45 blur-3xl dark:bg-[#C8102E]/20"
      />
      <div
        aria-hidden="true"
        className="tg-float-delayed pointer-events-none fixed bottom-10 right-1/3 h-48 w-48 rounded-full bg-[#C8102E]/15 blur-3xl dark:bg-[#C8102E]/10"
      />

      {/* LEFT COLUMN: Minimal header + One focused question + Sticky mobile footer */}
      <div className="relative z-10 flex min-h-[100dvh] w-full flex-col lg:w-[56%]">
        {/* Top bar */}
        <header className="tg-safe-top flex items-center justify-between gap-3 px-5 pb-3 sm:px-8 lg:px-12">
          <div className="flex items-center gap-2 font-display text-base font-extrabold tracking-tight text-[#24171B] dark:text-[#F4F4F5]">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#C8102E] to-[#C8102E] text-white shadow-sm">
              <Sparkles className="h-4 w-4" />
            </span>
            <span>
              Twiggy <span className="text-[#C8102E] dark:text-[#F0F0F3]">Genie</span>
            </span>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={toggleTheme}
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--tg-border)] bg-[var(--tg-surface)] text-[#C8102E] transition hover:bg-[#FFF1F3] dark:text-[#F0F0F3] dark:hover:bg-[#28282F]"
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSkipAll()}
              className="rounded-xl px-3 py-2 text-xs font-semibold text-[#7A636A] transition hover:bg-[#FFF1F3] hover:text-[#C8102E] disabled:opacity-50 dark:text-[#C4C4CC] dark:hover:bg-[#28282F]"
            >
              Skip for now
            </button>
          </div>
        </header>

        {/* Smooth progress bar */}
        <div className="px-5 sm:px-8 lg:px-12">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#7A636A] dark:text-[#9696A0]">
            <span>
              Question {step + 1} of {TOTAL_STEPS}
            </span>
            <span>{Math.round(progressPct)}%</span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#FFF1F3] dark:bg-[#2B2B33]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#C8102E] to-[#C8102E] transition-all duration-500 ease-out"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>

        {/* Focused single-question content area */}
        <main className="mx-auto flex w-full max-w-xl flex-1 flex-col justify-center px-5 py-6 sm:px-8 lg:px-12">
          <div key={step} className={animClass}>
            {/* Step 1: CITY */}
            {step === 0 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <MapPin className="h-3.5 w-3.5" /> Location
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  Where should we deliver your cravings?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Pick your city to discover real open restaurants and accurate menu pricing.
                </p>

                <div className="mt-7 grid gap-2.5 sm:grid-cols-2">
                  {SUPPORTED_CITIES.map((c) => {
                    const active = city === c
                    return (
                      <button
                        key={c}
                        type="button"
                        onClick={() => setCity(c)}
                        className={`group flex flex-col items-start rounded-2xl border p-4 text-left transition-all duration-200 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#FFF1F3]/85 ring-1 ring-[#C8102E] dark:border-[#C8102E] dark:bg-[#2C171C] dark:ring-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] hover:border-[#C8102E] hover:bg-[#FFF1F3]/60 dark:hover:bg-[#28282F]'
                        }`}
                      >
                        <div className="flex w-full items-center justify-between">
                          <span className="font-display text-base font-bold text-[#24171B] dark:text-[#F4F4F5]">
                            {c}
                          </span>
                          <span
                            className={`flex h-5 w-5 items-center justify-center rounded-full border transition ${
                              active
                                ? 'border-[#C8102E] bg-[#C8102E] text-white dark:border-[#C8102E] dark:bg-[#C8102E]'
                                : 'border-[#D8CCD0] dark:border-[#3F3F48]'
                            }`}
                          >
                            {active && <Check className="h-3 w-3" />}
                          </span>
                        </div>
                        <span className="mt-1 text-[11px] leading-snug text-[#5A464C] dark:text-[#C4C4CC]">
                          {CITY_HINTS[c]}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Step 2: DIETARY PREFERENCE */}
            {step === 1 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <Leaf className="h-3.5 w-3.5" /> Dietary Preference
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  How do you prefer to eat?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Twiggy Genie enforces this on the server for every menu, recommendation, and cart
                  update.
                </p>

                <div className="mt-7 space-y-2.5">
                  {DIET_OPTIONS.map((opt) => {
                    const active = diet === opt.value
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setDiet(opt.value)}
                        className={`flex w-full items-center justify-between rounded-2xl border px-4 py-3.5 text-left transition-all duration-200 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#FFF1F3]/85 ring-1 ring-[#C8102E] dark:border-[#C8102E] dark:bg-[#2C171C] dark:ring-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] hover:border-[#C8102E] hover:bg-[#FFF1F3]/60 dark:hover:bg-[#28282F]'
                        }`}
                      >
                        <div>
                          <p className="font-display text-base font-bold text-[#24171B] dark:text-[#F4F4F5]">
                            {opt.label}
                          </p>
                          <p className="text-xs text-[#5A464C] dark:text-[#C4C4CC]">{opt.desc}</p>
                        </div>
                        <span
                          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border transition ${
                            active
                              ? 'border-[#C8102E] bg-[#C8102E] text-white dark:border-[#C8102E] dark:bg-[#C8102E]'
                              : 'border-[#D8CCD0] dark:border-[#3F3F48]'
                          }`}
                        >
                          {active && <Check className="h-3.5 w-3.5" />}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Step 3: FOOD ALLERGIES */}
            {step === 2 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <ShieldAlert className="h-3.5 w-3.5" /> Food Allergies
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  Any ingredients we must strictly avoid?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Select all that apply. Dishes containing these allergens — or with missing
                  allergen info — are blocked automatically.
                </p>

                <div className="mt-7 flex flex-wrap gap-2.5">
                  {ALLERGEN_OPTIONS.map(({ value, label }) => {
                    const active = allergens.includes(value)
                    return (
                      <button
                        key={value}
                        type="button"
                        onClick={() => toggleMulti(value, allergens, setAllergens)}
                        className={`inline-flex items-center gap-2 rounded-full border px-5 py-3 text-sm font-semibold transition-all duration-200 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#C8102E] text-white shadow-sm dark:border-[#C8102E] dark:bg-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] text-[#24171B] hover:border-[#C8102E] hover:bg-[#FFF1F3] dark:text-[#F0F0F3] dark:hover:bg-[#28282F]'
                        }`}
                      >
                        {active && <Check className="h-4 w-4" />}
                        {label}
                      </button>
                    )
                  })}
                </div>

                {diet === 'vegan' && (
                  <p className="mt-5 rounded-2xl bg-[#FFF1F3] px-4 py-3 text-xs text-[#C8102E] ring-1 ring-[#F2CBD2] dark:bg-[#242429] dark:text-[#F0F0F3] dark:ring-[#2D2D33]">
                    Because you selected <strong>Vegan</strong>, dairy and egg are also excluded
                    automatically by our backend guardrails.
                  </p>
                )}

                {allergens.length === 0 && (
                  <p className="mt-5 text-xs text-[#7A636A] dark:text-[#9696A0]">
                    No allergies selected — you can tap <strong>Continue</strong> or{' '}
                    <strong>Skip</strong> to move on.
                  </p>
                )}
              </div>
            )}

            {/* Step 4: PREFERRED CUISINES */}
            {step === 3 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <Utensils className="h-3.5 w-3.5" /> Preferred Cuisines
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  Which cuisines excite you most?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Pick as many as you like — we&apos;ll still keep every kitchen searchable.
                </p>

                <div className="mt-7 grid grid-cols-2 gap-2.5 sm:grid-cols-2">
                  {SUPPORTED_CUISINES.map((c) => {
                    const active = cuisines.includes(c)
                    return (
                      <button
                        key={c}
                        type="button"
                        onClick={() => toggleMulti(c, cuisines, setCuisines)}
                        className={`flex items-center justify-between rounded-2xl border px-4 py-3.5 text-left text-sm font-semibold transition-all duration-200 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#FFF1F3]/90 text-[#C8102E] ring-1 ring-[#C8102E] dark:border-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3] dark:ring-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] text-[#24171B] hover:border-[#C8102E] hover:bg-[#FFF1F3]/60 dark:text-[#C4C4CC] dark:hover:bg-[#28282F]'
                        }`}
                      >
                        <span className="truncate pr-2">{c}</span>
                        {active && <Check className="h-4 w-4 shrink-0" />}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Step 5: FAVOURITE DISHES */}
            {step === 4 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <Heart className="h-3.5 w-3.5" /> Favourite Dishes (Optional)
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  Any go-to dishes you love?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Tap real menu suggestions below or type dishes separated by commas.
                </p>

                <input
                  value={favDishes}
                  onChange={(e) => setFavDishes(e.target.value)}
                  placeholder="e.g., Masala Dosa, Veg Dum Biryani, Sprouts Chaat"
                  className="mt-6 w-full rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-3.5 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                />

                <div className="mt-5 flex flex-wrap gap-2">
                  {DISH_SUGGESTIONS.map((dishName) => {
                    const active = parsedFavDishes.some(
                      (d) => d.toLowerCase() === dishName.toLowerCase(),
                    )
                    return (
                      <button
                        key={dishName}
                        type="button"
                        onClick={() => toggleSuggestedDish(dishName)}
                        className={`rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-all duration-150 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#C8102E] text-white dark:border-[#C8102E] dark:bg-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] text-[#5A464C] hover:border-[#C8102E] hover:text-[#C8102E] dark:text-[#C4C4CC] dark:hover:text-[#F4F4F5]'
                        }`}
                      >
                        {active ? '✓ ' : '+ '}
                        {dishName}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Step 6: DEFAULT BUDGET */}
            {step === 5 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <Wallet className="h-3.5 w-3.5" /> Default Budget
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  What do you usually spend per meal?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Choose a preset or enter a custom limit in rupees.
                </p>

                <div className="mt-7 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                  {BUDGET_PRESETS.map((preset) => {
                    const active = budget.trim() === preset.value
                    return (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => setBudget(preset.value)}
                        className={`rounded-2xl border p-3.5 text-left transition-all duration-200 ${
                          active
                            ? 'tg-select-pop border-[#C8102E] bg-[#FFF1F3]/90 ring-1 ring-[#C8102E] dark:border-[#C8102E] dark:bg-[#2C171C] dark:ring-[#C8102E]'
                            : 'border-[var(--tg-border)] bg-[var(--tg-surface)] hover:border-[#C8102E] dark:hover:bg-[#28282F]'
                        }`}
                      >
                        <p className="font-display text-lg font-extrabold text-[#24171B] dark:text-[#F4F4F5]">
                          {preset.label}
                        </p>
                        <p className="mt-0.5 text-[10px] text-[#5A464C] dark:text-[#C4C4CC]">
                          {preset.hint}
                        </p>
                      </button>
                    )
                  })}
                </div>

                <div className="mt-5">
                  <label
                    htmlFor="onb-budget-custom"
                    className="block text-xs font-semibold text-[#5A464C] dark:text-[#C4C4CC]"
                  >
                    Or enter a custom amount (₹)
                  </label>
                  <input
                    id="onb-budget-custom"
                    type="number"
                    min={0}
                    max={100000}
                    inputMode="numeric"
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="e.g., 500"
                    className="mt-1.5 w-full rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                  />
                </div>
              </div>
            )}

            {/* Step 7: STRUCTURED DELIVERY ADDRESS */}
            {step === 6 && (
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-widest text-[#C8102E]">
                  <Home className="h-3.5 w-3.5" /> Delivery Address (Optional)
                </p>
                <h1 className="mt-2 font-display text-3xl font-extrabold tracking-tight text-[#24171B] sm:text-4xl dark:text-[#F4F4F5]">
                  Where should orders arrive?
                </h1>
                <p className="mt-2 text-sm text-[#5A464C] dark:text-[#C4C4CC]">
                  Enter your delivery details below, or tap <strong>Skip</strong> to add them later
                  in Settings.
                </p>

                <div className="mt-6 space-y-3.5">
                  {/* City (auto-populated from Step 1, read-only with Change button) */}
                  <div className="flex items-center justify-between gap-3 rounded-2xl border border-[var(--tg-border)] bg-[#FFF1F3]/80 px-4 py-3 dark:bg-[#242429]">
                    <div className="min-w-0">
                      <p className="text-[10px] font-bold uppercase tracking-wider text-[#C8102E]">
                        City (selected in Step 1)
                      </p>
                      <p className="truncate font-display text-sm font-bold text-[#24171B] dark:text-[#F4F4F5]">
                        {city}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={goToCityStep}
                      className="shrink-0 rounded-xl border border-[#D8CCD0] bg-[var(--tg-surface)] px-3 py-1.5 text-xs font-semibold text-[#C8102E] transition hover:bg-[#FFF1F3] dark:border-[#3F3F48] dark:text-[#F0F0F3] dark:hover:bg-[#381C22]"
                    >
                      Change
                    </button>
                  </div>

                  {/* Door / Flat Number (required) */}
                  <div>
                    <label
                      htmlFor="onb-door-no"
                      className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                    >
                      Door / Flat Number <span className="text-[#C8102E] dark:text-[#FF9AAB]">*</span>
                    </label>
                    <input
                      id="onb-door-no"
                      type="text"
                      maxLength={80}
                      value={structuredAddr.doorNo}
                      onChange={(e) => {
                        const value = e.target.value
                        setStructuredAddr((prev) => ({ ...prev, doorNo: value }))
                        if (addressErrors.doorNo) {
                          setAddressErrors((prev) => ({ ...prev, doorNo: '' }))
                        }
                      }}
                      placeholder="Flat 203, Door No. 12A"
                      className={`mt-1.5 w-full rounded-2xl border bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26] ${
                        addressErrors.doorNo
                          ? 'border-red-400'
                          : 'border-[var(--tg-border-strong)]'
                      }`}
                    />
                    {addressErrors.doorNo && (
                      <p className="mt-1 text-[11px] font-medium text-red-600 dark:text-rose-300">
                        {addressErrors.doorNo}
                      </p>
                    )}
                  </div>

                  {/* Address Line 1 (required) */}
                  <div>
                    <label
                      htmlFor="onb-addr-1"
                      className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                    >
                      Address Line 1 <span className="text-[#C8102E] dark:text-[#FF9AAB]">*</span>
                    </label>
                    <input
                      id="onb-addr-1"
                      type="text"
                      maxLength={160}
                      value={structuredAddr.addressLine1}
                      onChange={(e) => {
                        const value = e.target.value
                        setStructuredAddr((prev) => ({ ...prev, addressLine1: value }))
                        if (addressErrors.addressLine1) {
                          setAddressErrors((prev) => ({ ...prev, addressLine1: '' }))
                        }
                      }}
                      placeholder="Building name and street name"
                      className={`mt-1.5 w-full rounded-2xl border bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26] ${
                        addressErrors.addressLine1
                          ? 'border-red-400'
                          : 'border-[var(--tg-border-strong)]'
                      }`}
                    />
                    {addressErrors.addressLine1 && (
                      <p className="mt-1 text-[11px] font-medium text-red-600 dark:text-rose-300">
                        {addressErrors.addressLine1}
                      </p>
                    )}
                  </div>

                  {/* Address Line 2 (optional) */}
                  <div>
                    <label
                      htmlFor="onb-addr-2"
                      className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                    >
                      Address Line 2{' '}
                      <span className="font-normal text-[#7A636A] dark:text-[#9696A0]">
                        (Optional)
                      </span>
                    </label>
                    <input
                      id="onb-addr-2"
                      type="text"
                      maxLength={160}
                      value={structuredAddr.addressLine2}
                      onChange={(e) =>
                        setStructuredAddr((prev) => ({ ...prev, addressLine2: e.target.value }))
                      }
                      placeholder="Area or locality"
                      className="mt-1.5 w-full rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                    />
                  </div>

                  {/* Landmark (optional) */}
                  <div>
                    <label
                      htmlFor="onb-landmark"
                      className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                    >
                      Landmark{' '}
                      <span className="font-normal text-[#7A636A] dark:text-[#9696A0]">
                        (Optional)
                      </span>
                    </label>
                    <input
                      id="onb-landmark"
                      type="text"
                      maxLength={120}
                      value={structuredAddr.landmark}
                      onChange={(e) =>
                        setStructuredAddr((prev) => ({ ...prev, landmark: e.target.value }))
                      }
                      placeholder="Near a school or bus stop"
                      className="mt-1.5 w-full rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26]"
                    />
                  </div>

                  {/* State & PIN Code */}
                  <div className="grid gap-3.5 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor="onb-state"
                        className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                      >
                        State <span className="text-[#C8102E] dark:text-[#FF9AAB]">*</span>
                      </label>
                      <input
                        id="onb-state"
                        type="text"
                        maxLength={80}
                        value={structuredAddr.state}
                        onChange={(e) => {
                          const value = e.target.value
                          setStructuredAddr((prev) => ({
                            ...prev,
                            state: value,
                            stateEdited: true,
                          }))
                          if (addressErrors.state) {
                            setAddressErrors((prev) => ({ ...prev, state: '' }))
                          }
                        }}
                        placeholder="e.g., Karnataka"
                        className={`mt-1.5 w-full rounded-2xl border bg-[var(--tg-surface)] px-4 py-3 text-sm outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26] ${
                          addressErrors.state
                            ? 'border-red-400'
                            : 'border-[var(--tg-border-strong)]'
                        }`}
                      />
                      {addressErrors.state && (
                        <p className="mt-1 text-[11px] font-medium text-red-600 dark:text-rose-300">
                          {addressErrors.state}
                        </p>
                      )}
                    </div>

                    <div>
                      <label
                        htmlFor="onb-pin"
                        className="block text-xs font-semibold text-[#24171B] dark:text-[#F0F0F3]"
                      >
                        PIN Code <span className="text-[#C8102E] dark:text-[#FF9AAB]">*</span>
                      </label>
                      <input
                        id="onb-pin"
                        type="text"
                        inputMode="numeric"
                        maxLength={6}
                        value={structuredAddr.pinCode}
                        onChange={(e) => {
                          const digits = e.target.value.replace(/\D/g, '').slice(0, 6)
                          setStructuredAddr((prev) => ({ ...prev, pinCode: digits }))
                          if (addressErrors.pinCode) {
                            setAddressErrors((prev) => ({ ...prev, pinCode: '' }))
                          }
                        }}
                        placeholder="6-digit PIN (e.g., 560038)"
                        className={`mt-1.5 w-full rounded-2xl border bg-[var(--tg-surface)] px-4 py-3 font-mono text-sm tracking-wider outline-none transition focus:border-[#C8102E] focus:ring-2 focus:ring-[#FFF1F3] dark:focus:border-[#C8102E] dark:focus:ring-[#4A1C26] ${
                          addressErrors.pinCode
                            ? 'border-red-400'
                            : 'border-[var(--tg-border-strong)]'
                        }`}
                      />
                      {addressErrors.pinCode && (
                        <p className="mt-1 text-[11px] font-medium text-red-600 dark:text-rose-300">
                          {addressErrors.pinCode}
                        </p>
                      )}
                    </div>
                  </div>
                </div>

                <p className="mt-3 text-xs text-[#7A636A] dark:text-[#9696A0]">
                  Without exact GPS coordinates, delivery ETAs remain clearly labeled city-level
                  estimates.
                </p>
              </div>
            )}
          </div>

          {error && (
            <div className="mt-5 flex items-start gap-2 rounded-2xl bg-red-50 p-3 text-xs text-red-700 ring-1 ring-red-200">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
        </main>

        {/* Bottom sticky navigation bar (thumb-friendly on mobile, clean on desktop) */}
        <footer className="tg-safe-bottom sticky bottom-0 border-t border-[var(--tg-border)] bg-[var(--tg-bg)]/95 px-5 py-3.5 backdrop-blur-md sm:px-8 lg:px-12">
          <div className="mx-auto flex w-full max-w-xl items-center justify-between gap-3">
            <button
              type="button"
              disabled={step === 0 || saving}
              onClick={goBack}
              className="inline-flex items-center gap-1.5 rounded-2xl border border-[var(--tg-border-strong)] bg-[var(--tg-surface)] px-4 py-3 text-sm font-semibold text-[#24171B] transition hover:bg-[#FFF1F3] disabled:cursor-not-allowed disabled:opacity-40 dark:text-[#F0F0F3] dark:hover:bg-[#28282F]"
            >
              <ArrowLeft className="h-4 w-4" /> Back
            </button>

            <div className="flex items-center gap-2.5">
              {stepCanSkip && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSkipStep()}
                  className="rounded-2xl px-4 py-3 text-sm font-semibold text-[#7A636A] transition hover:bg-[#FFF1F3] hover:text-[#C8102E] disabled:opacity-50 dark:text-[#C4C4CC] dark:hover:bg-[#28282F]"
                >
                  Skip
                </button>
              )}

              <button
                type="button"
                disabled={saving}
                onClick={() => void goNext()}
                className="inline-flex min-w-[132px] items-center justify-center gap-2 rounded-2xl bg-[#C8102E] px-6 py-3 text-sm font-bold text-white shadow-md transition hover:bg-[#A30D26] disabled:bg-[#C8102E]/50 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
              >
                {saving ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : step === TOTAL_STEPS - 1 ? (
                  <CheckCircle2 className="h-4 w-4" />
                ) : (
                  <ArrowRight className="h-4 w-4" />
                )}
                {saving
                  ? 'Saving…'
                  : step === TOTAL_STEPS - 1
                    ? 'Finish Setup'
                    : 'Continue'}
              </button>
            </div>
          </div>
        </footer>
      </div>

      {/* RIGHT COLUMN (Desktop): Full-height editorial food photography panel */}
      <aside className="relative hidden overflow-hidden border-l border-[var(--tg-border)] bg-[#24171B] lg:block lg:w-[44%]">
        <img
          key={currentVisual.image}
          src={currentVisual.image}
          alt={currentVisual.alt}
          className="tg-photo-settle h-full w-full object-cover"
        />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#24171B]/85 via-[#24171B]/25 to-[#24171B]/15" />

        {/* Subtle minimal floating food accent card */}
        <div className="tg-float-slow absolute bottom-10 left-8 right-8 rounded-3xl border border-white/20 bg-[#211519]/75 p-6 text-[#FFFFFF] shadow-2xl backdrop-blur-md">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-[#FFF1F3]/20 px-3 py-1 text-[11px] font-semibold text-[#FFF1F3]">
            <VisualIcon className="h-3.5 w-3.5" /> {currentVisual.eyebrow}
          </span>
          <p className="mt-3 font-display text-xl font-bold leading-snug">
            {currentVisual.caption}
          </p>
        </div>
      </aside>
    </div>
  )
}
