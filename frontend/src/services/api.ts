import type {
  CartResponse,
  ChatResponse,
  ConversationDetail,
  ConversationListResponse,
  ConversationSummary,
  Dish,
  MenuResponse,
  OrderListResponse,
  OrderPreviewResponse,
  OrderResponse,
  RecommendationListResponse,
  RestaurantListResponse,
  RestaurantSummary,
  TokenResponse,
  UserProfile,
} from '../types/api'

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || 'http://127.0.0.1:8000'
export const API_BASE_URL = RAW_BASE.replace(/\/+$/, '')

const TOKEN_STORAGE_KEY = 'twiggy_genie_token'
const REFRESH_TOKEN_STORAGE_KEY = 'twiggy_genie_refresh_token'

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY)
  } catch {
    return null
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token)
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY)
    }
  } catch {
    // Ignore storage errors (e.g., restricted incognito mode).
  }
}

export function getStoredRefreshToken(): string | null {
  try {
    return localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY)
  } catch {
    return null
  }
}

export function setStoredRefreshToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, token)
    } else {
      localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY)
    }
  } catch {
    // Ignore storage errors.
  }
}

export class ApiError extends Error {
  status: number
  code?: string
  detail: unknown

  constructor(message: string, status: number, detail?: unknown, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.code = code
  }
}

let unauthorizedHandler: (() => void) | null = null

export function registerUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

function extractErrorMessage(body: unknown, fallbackStatus: number): string {
  if (!body || typeof body !== 'object') {
    return `Request failed (HTTP ${fallbackStatus}).`
  }
  const detail = (body as { detail?: unknown }).detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const obj = detail as { message?: string; reasons?: string[] }
    if (Array.isArray(obj.reasons) && obj.reasons.length > 0) {
      return `${obj.message || 'Request blocked'}: ${obj.reasons.join(' ')}`
    }
    if (obj.message) return obj.message
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (typeof item === 'object' && item && 'msg' in item ? String(item.msg) : String(item)))
      .join('; ')
  }
  return `Request failed (HTTP ${fallbackStatus}).`
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  {
    skipAuthRedirect = false,
    timeoutMs = 25000,
  }: { skipAuthRedirect?: boolean; timeoutMs?: number } = {},
): Promise<T> {
  const token = getStoredToken()
  const headers = new Headers(options.headers || {})
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json')
  }
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  // Combine caller AbortSignal (for filter cancellation) with a bounded timeout signal.
  const controller = new AbortController()
  let timedOut = false
  const callerSignal = options.signal
  const onCallerAbort = () => controller.abort(callerSignal?.reason)
  if (callerSignal) {
    if (callerSignal.aborted) {
      throw new DOMException('Request aborted', 'AbortError')
    }
    callerSignal.addEventListener('abort', onCallerAbort, { once: true })
  }
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      signal: controller.signal,
    })
  } catch (err) {
    if (callerSignal?.aborted) {
      throw err instanceof Error ? err : new DOMException('Request aborted', 'AbortError')
    }
    if (timedOut) {
      throw new ApiError(
        `Request timed out after ${Math.round(timeoutMs / 1000)}s. Please try again.`,
        408,
      )
    }
    throw new ApiError(
      `Cannot reach Twiggy Genie backend at ${API_BASE_URL}. Make sure FastAPI is running.`,
      0,
    )
  } finally {
    window.clearTimeout(timer)
    if (callerSignal) {
      callerSignal.removeEventListener('abort', onCallerAbort)
    }
  }

  const text = await response.text()
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = text
    }
  }

  if (!response.ok) {
    if (response.status === 401 && !skipAuthRedirect && unauthorizedHandler) {
      unauthorizedHandler()
    }
    const rawDetail =
      parsed && typeof parsed === 'object' ? (parsed as { detail?: unknown }).detail : undefined
    const errCode =
      rawDetail && typeof rawDetail === 'object' && 'code' in rawDetail
        ? String((rawDetail as { code?: unknown }).code || '')
        : undefined
    throw new ApiError(extractErrorMessage(parsed, response.status), response.status, parsed, errCode)
  }

  return parsed as T
}

function buildQuery(params: Record<string, string | number | boolean | string[] | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) {
      v.forEach((item) => search.append(k, item))
    } else {
      search.set(k, String(v))
    }
  }
  const qs = search.toString()
  return qs ? `?${qs}` : ''
}

export const api = {
  // Health & bounded cold-start readiness check (read-only; NEVER retries mutations!)
  health: (timeoutMs = 10000) =>
    request<{ status: string; service: string }>('/health', {}, { skipAuthRedirect: true, timeoutMs }),

  waitForHealth: async ({
    maxWaitMs = 60000,
    onAttempt,
  }: {
    maxWaitMs?: number
    onAttempt?: (attempt: number, elapsedMs: number) => void
  } = {}): Promise<boolean> => {
    const started = Date.now()
    let attempt = 0
    let delayMs = 2000
    while (Date.now() - started < maxWaitMs) {
      attempt += 1
      onAttempt?.(attempt, Date.now() - started)
      try {
        const res = await request<{ status: string; service: string }>(
          '/health',
          {},
          { skipAuthRedirect: true, timeoutMs: 12000 },
        )
        if (res && (res.status === 'healthy' || res.status === 'ok')) return true
      } catch {
        // Server still waking up — bounded backoff below.
      }
      if (Date.now() - started + delayMs >= maxWaitMs) break
      await new Promise((resolve) => window.setTimeout(resolve, delayMs))
      delayMs = Math.min(5000, Math.round(delayMs * 1.4))
    }
    return false
  },

  // Auth
  signup: (payload: { email: string; password: string; confirm_password: string }) =>
    request<TokenResponse>(
      '/api/auth/signup',
      { method: 'POST', body: JSON.stringify(payload) },
      { skipAuthRedirect: true, timeoutMs: 45000 },
    ),

  refreshToken: (refreshToken: string) =>
    request<TokenResponse>(
      '/api/auth/refresh',
      { method: 'POST', body: JSON.stringify({ refresh_token: refreshToken }) },
      { skipAuthRedirect: true, timeoutMs: 25000 },
    ),

  login: (email: string, password: string) =>
    request<TokenResponse>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) },
      { skipAuthRedirect: true, timeoutMs: 45000 },
    ),

  logout: (refreshToken?: string | null) =>
    request<{ message: string }>(
      '/api/auth/logout',
      {
        method: 'POST',
        body: JSON.stringify({ refresh_token: refreshToken || null }),
      },
      { skipAuthRedirect: true },
    ),

  // Profile & Onboarding
  getProfile: () => request<UserProfile>('/api/profile'),
  updateProfile: (
    payload: Partial<
      Pick<
        UserProfile,
        | 'name'
        | 'delivery_address'
        | 'city'
        | 'lat'
        | 'lng'
        | 'allergens'
        | 'default_budget'
        | 'food_preferences'
        | 'onboarding_completed'
      >
    > & { diet?: string; is_vegan?: boolean },
  ) => request<UserProfile>('/api/profile', { method: 'PATCH', body: JSON.stringify(payload) }),

  // Restaurants & Dishes
  searchRestaurants: (
    params: {
      q?: string
      city?: string
      cuisine?: string
      min_rating?: number
      max_price_band?: number
      is_open?: boolean
      max_eta_minutes?: number
      limit?: number
      offset?: number
    },
    opts?: { signal?: AbortSignal },
  ) => request<RestaurantListResponse>(`/api/restaurants${buildQuery(params)}`, { signal: opts?.signal }),

  getRestaurant: (id: string, opts?: { signal?: AbortSignal }) =>
    request<RestaurantSummary>(`/api/restaurants/${encodeURIComponent(id)}`, { signal: opts?.signal }),

  getMenu: (
    restaurantId: string,
    params: {
      q?: string
      veg_type?: string
      jain_only?: boolean
      exclude_allergens?: string[]
      max_price?: number
      max_prep_minutes?: number
      min_rating?: number
      min_spice?: number
      max_spice?: number
      safe_only?: boolean
    } = {},
    opts?: { signal?: AbortSignal },
  ) =>
    request<MenuResponse>(
      `/api/restaurants/${encodeURIComponent(restaurantId)}/menu${buildQuery(params)}`,
      { signal: opts?.signal },
    ),

  searchDishes: (
    params: Record<string, string | number | boolean | string[] | undefined>,
    opts?: { signal?: AbortSignal },
  ) => request<Dish[]>(`/api/dishes${buildQuery(params)}`, { signal: opts?.signal }),

  getRecommendations: (params: {
    q?: string
    city?: string
    cuisine?: string
    max_price?: number
    min_spice?: number
    max_spice?: number
    jain_only?: boolean
    limit?: number
  } = {}) =>
    request<RecommendationListResponse>(`/api/recommendations${buildQuery(params)}`, {
      cache: 'no-store',
    }),

  // Cart
  getCart: () => request<CartResponse>('/api/cart'),
  addToCart: (dishId: string, quantity = 1, replaceCart = false) =>
    request<CartResponse>('/api/cart/items', {
      method: 'POST',
      body: JSON.stringify({ dish_id: dishId, quantity, replace_cart: replaceCart }),
    }),
  updateCartItem: (dishId: string, quantity: number) =>
    request<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ quantity }),
    }),
  removeCartItem: (dishId: string) =>
    request<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'DELETE' }),
  clearCart: () => request<CartResponse>('/api/cart', { method: 'DELETE' }),

  // Orders
  previewOrder: (payload: { delivery_address?: string | null; delivery_city?: string | null } = {}) =>
    request<OrderPreviewResponse>('/api/orders/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  placeOrder: (confirmationId: string, extraConfirmation = false) =>
    request<OrderResponse>('/api/orders', {
      method: 'POST',
      body: JSON.stringify({ confirmation_id: confirmationId, extra_confirmation: extraConfirmation }),
    }),
  listOrders: () => request<OrderListResponse>('/api/orders'),
  trackOrder: (orderId: string) => request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}`),
  advanceOrder: (orderId: string) =>
    request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/advance`, { method: 'POST' }),
  cancelOrder: (orderId: string, reason?: string) =>
    request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  // AI Agent & Conversations
  sendChatMessage: (message: string, conversationId?: string | null) =>
    request<ChatResponse>(
      '/api/chat',
      {
        method: 'POST',
        body: JSON.stringify({ message, conversation_id: conversationId || null }),
      },
      { timeoutMs: 40000 },
    ),
  listConversations: () => request<ConversationListResponse>('/api/conversations'),
  createConversation: (title?: string) =>
    request<ConversationSummary>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    }),
  getConversation: (id: string) => request<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`),
  deleteConversation: (id: string) =>
    request<{ message: string }>(`/api/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' }),
}
