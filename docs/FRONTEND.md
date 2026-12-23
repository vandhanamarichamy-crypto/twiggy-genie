# Twiggy Genie — Frontend Guide (React + Vite + TypeScript)

## 1. Quick Start (Windows PowerShell)

### Start the backend first (Terminal 1)
```powershell
cd "E:\New folder\twiggy-genie\backend"
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### Start the frontend (Terminal 2)
```powershell
cd "E:\New folder\twiggy-genie\frontend"
npm install
npm run dev
```

Open `http://127.0.0.1:5173` in Chrome/Edge (recommended for Web Speech API voice input).

### Production build
```powershell
cd "E:\New folder\twiggy-genie\frontend"
npm run build
```

---

## 2. Environment Variables

Copy `frontend/.env.example` to `frontend/.env` if you need to override the API URL:

```env
VITE_API_BASE_URL=http://127.0.0.1:8000
```

In Vercel production, set `VITE_API_BASE_URL` to your deployed Render backend URL (no trailing slash). **Never put API keys or JWT secrets in `VITE_` variables.**

---

## 3. Folder & Component Architecture

- **`src/types/api.ts`** — TypeScript interfaces mirroring FastAPI Pydantic responses.
- **`src/services/api.ts`** — Single typed `fetch` wrapper attaching the Bearer JWT, parsing structured error messages, and triggering auto-logout on `401 Unauthorized`.
- **`src/context/AuthContext.tsx`** — Manages login, signup, logout, profile refreshes, session expiry notices, and token persistence in `localStorage`.
- **`src/context/CartContext.tsx`** — Shared live cart state synced across manual menu/drawer actions **and** AI chat tool calls (`applyCartSnapshot` / `refreshCart`).
- **`src/hooks/useSpeechToText.ts` & `useTextToSpeech.ts`** — Browser Web Speech API wrappers with graceful fallbacks for unsupported browsers or denied microphone permissions.
- **`src/components/`** — Reusable UI: `Navbar`, `ProtectedRoute`, `RestaurantCard`, `DishCard`, `CartDrawer`, `AgentTracePanel`, `OrderTrackerBar`, `Layout`.
- **`src/pages/`** — 12 connected pages:
  - Public: Landing (`/`), Login (`/login`), Signup (`/signup`), Search (`/search`), Restaurant & Menu (`/restaurants/:id`)
  - Protected: Home Discovery (`/home`), Genie AI Chat (`/chat`), Profile (`/profile`), Checkout (`/checkout`), Order Confirmation (`/orders/confirmed/:id`), Live Order Tracking (`/orders/:id`), Order History (`/orders`)

---

## 4. Key Safety & UX Behaviors

- **Voice Ordering:** Tapping the mic captures speech (`en-IN`) into the **editable input box**. Nothing is ever auto-sent or auto-ordered; the user can edit the transcript and submit through the exact same `/api/chat` LangGraph + MCP flow.
- **Agent Transparency:** `AgentTracePanel` shows real tool names, execution time (`ms`), redacted arguments, guardrail events, an `MCP` vs `REST API` badge, and an honest `Gemini Flash` vs `Deterministic Fallback` engine badge.
- **Live Order Tracking:** Polls `GET /api/orders/{id}` every 5 seconds while an order is active and includes an authenticated **Simulate Next Status** demo control plus **Cancel Order** (allowed only in `PLACED`, `ACCEPTED`, `PREPARING`).
