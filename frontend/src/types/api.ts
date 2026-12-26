// TypeScript definitions matching Twiggy Genie FastAPI Pydantic schemas.

export type DietType = 'veg' | 'nonveg' | 'jain' | 'egg'
export type DietChoice = DietType | 'vegan'

export const SUPPORTED_CITIES = [
  'Bengaluru',
  'Mumbai',
  'Delhi',
  'Hyderabad',
  'Pune',
  'Chennai',
] as const

export const SUPPORTED_CUISINES = [
  'South Indian',
  'North Indian',
  'Chinese',
  'Biryani',
  'Street Food',
  'Healthy',
  'Desserts',
  'Seafood',
] as const

export const ALLERGEN_OPTIONS = [
  { value: 'dairy', label: 'Dairy' },
  { value: 'egg', label: 'Egg' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'peanut', label: 'Peanut' },
  { value: 'shellfish', label: 'Shellfish' },
  { value: 'soy', label: 'Soy' },
  { value: 'tree_nut', label: 'Tree Nut' },
] as const

export const DIET_OPTIONS: { value: DietChoice; label: string; desc?: string }[] = [
  { value: 'veg', label: 'Vegetarian', desc: 'Plant-based & dairy' },
  { value: 'vegan', label: 'Vegan', desc: 'Strictly no meat, egg, or dairy' },
  { value: 'jain', label: 'Jain', desc: 'Jain-friendly vegetarian only' },
  { value: 'egg', label: 'Eggetarian', desc: 'Vegetarian + eggs' },
  { value: 'nonveg', label: 'Non-vegetarian', desc: 'All cuisines allowed' },
]

export interface UserProfile {
  id: string
  name: string
  email: string
  delivery_address: string | null
  city: string
  lat: number | null
  lng: number | null
  diet: DietType
  is_vegan?: boolean
  allergens: string[]
  default_budget: number | null
  food_preferences: {
    vegan?: boolean
    preferred_cuisines?: string[]
    favorite_dishes?: string[]
    [key: string]: unknown
  }
  is_eval_user: boolean
  email_verified?: boolean
  onboarding_completed?: boolean
  created_at: string
  updated_at: string
}

export interface TokenResponse {
  token: string
  refresh_token?: string | null
  token_type: string
  expires_in: number
  user: UserProfile
}

export interface SignupResponse {
  message: string
  email: string
  requires_verification: boolean
  expires_in_seconds: number
  resend_cooldown_seconds: number
}

export interface MessageResponse {
  message: string
}

export interface EmailProviderStatus {
  configured: boolean
  provider: string | null
}

export interface ETABreakdown {
  prep_minutes: number
  travel_minutes: number
  eta_minutes: number
  distance_km: number | null
  eta_method: string
  eta_is_estimate: boolean
  note: string
}

export interface DishSafetyInfo {
  allowed: boolean
  reasons: string[]
  warnings: string[]
  allergen_status: string
  checks: Record<string, string>
}

export interface RestaurantSummary {
  id: string
  name: string
  city: string
  cuisine: string
  description: string
  prompt_injection_detected: boolean
  lat: number
  lng: number
  rating: number
  open_hours: string
  is_open: boolean
  price_band: number
  eta: ETABreakdown
}

export interface RestaurantListResponse {
  total: number
  restaurants: RestaurantSummary[]
}

export interface Dish {
  id: string
  restaurant_id: string
  restaurant_name: string | null
  restaurant_is_open: boolean | null
  city: string | null
  cuisine: string | null
  name: string
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean
  spice_level: number
  allergens: string[] | null
  allergen_status: string
  price: number
  prep_minutes: number
  rating: number
  eta: ETABreakdown | null
  safety: DishSafetyInfo | null
}

export interface MenuResponse {
  restaurant: RestaurantSummary
  total_dishes: number
  filtered_out_count: number
  guardrail_notes: string[]
  dishes: Dish[]
}

export interface RecommendationItem {
  dish: Dish
  explanation: string
  score: number
}

export interface RecommendationListResponse {
  total: number
  profile_applied: Record<string, unknown>
  recommendations: RecommendationItem[]
}

export interface CartItem {
  dish_id: string
  dish_name: string
  veg_type: string
  jain_friendly: boolean
  spice_level: number
  allergens: string[] | null
  quantity: number
  unit_price: number
  line_total: number
  prep_minutes: number
  safety: DishSafetyInfo | null
}

export interface CartResponse {
  cart_id: number
  user_id: string
  restaurant_id: string | null
  restaurant_name: string | null
  restaurant_is_open: boolean | null
  item_count: number
  items: CartItem[]
  subtotal: number
  delivery_fee: number
  total_amount: number
  requires_high_value_confirmation: boolean
  eta: ETABreakdown | null
  warnings: string[]
}

export interface OrderPreviewResponse {
  confirmation_id: string
  status: string
  expires_at: string
  restaurant_id: string
  restaurant_name: string
  delivery_address: string
  delivery_city: string
  items: CartItem[]
  subtotal: number
  delivery_fee: number
  total_amount: number
  requires_extra_confirmation: boolean
  extra_confirmation_message: string | null
  cart_hash: string
  eta: ETABreakdown
  warnings: string[]
}

export interface OrderItem {
  dish_id: string | null
  dish_name: string
  unit_price: number
  quantity: number
  line_total: number
}

export type OrderStatus =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED'

export interface OrderResponse {
  id: string
  user_id: string
  restaurant_id: string | null
  restaurant_name: string
  confirmation_id: string | null
  status: OrderStatus
  subtotal: number
  delivery_fee: number
  total_amount: number
  delivery_address: string
  delivery_city: string
  eta_minutes: number | null
  eta_is_estimate: boolean
  cancellation_reason: string | null
  items: OrderItem[]
  placed_at: string
  accepted_at: string | null
  preparing_at: string | null
  out_for_delivery_at: string | null
  delivered_at: string | null
  cancelled_at: string | null
  updated_at: string
}

export interface OrderListResponse {
  total: number
  orders: OrderResponse[]
}

export interface ToolTraceItem {
  tool: string
  via: 'mcp' | 'commerce_api' | string
  arguments: Record<string, unknown>
  status: 'success' | 'error' | 'blocked' | string
  duration_ms: number
  summary: string
  error: string | null
}

export interface GuardrailEventItem {
  check: string
  status: 'passed' | 'blocked' | 'warning' | 'info' | string
  detail: string
}

export interface ChatDishCard extends Dish {
  suggested_quantity?: number
}

export interface LatencyBreakdown {
  total_ms: number
  intent_llm_ms: number
  mcp_tools_ms: number
  reply_llm_ms: number
  orchestration_ms: number
  db_persist_ms?: number
  gemini_calls: number
  reply_polish_skipped: boolean
}

export interface ChatResponse {
  conversation_id: string
  reply: string
  intent: string
  engine_used: 'gemini' | 'deterministic_fallback' | string
  fallback_reason: string | null
  needs_clarification: boolean
  tool_traces: ToolTraceItem[]
  guardrail_events: GuardrailEventItem[]
  cart: CartResponse | null
  order_preview: OrderPreviewResponse | null
  order: OrderResponse | null
  restaurants?: RestaurantSummary[]
  dishes?: ChatDishCard[]
  order_options?: OrderResponse[]
  active_restaurant_id: string | null
  awaiting_confirmation: boolean
  awaiting_high_value_confirmation: boolean
  latency?: LatencyBreakdown
}

export interface ConversationMessage {
  id: number
  role: 'user' | 'assistant' | 'tool' | 'system'
  content: string
  tool_traces: ToolTraceItem[] | null
  guardrail_events: GuardrailEventItem[] | null
  created_at: string
}

export interface ConversationSummary {
  id: string
  title: string
  active_restaurant_id: string | null
  context_summary: string | null
  message_count: number
  created_at: string
  updated_at: string
}

export interface ConversationListResponse {
  total: number
  conversations: ConversationSummary[]
}

export interface ConversationDetail {
  id: string
  title: string
  active_restaurant_id: string | null
  context_summary: string | null
  state_json: Record<string, unknown>
  messages: ConversationMessage[]
  created_at: string
  updated_at: string
}
