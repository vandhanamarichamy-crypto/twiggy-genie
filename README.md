# Twiggy Genie — Agentic AI Food Ordering Platform

**India AI Open – Round 2**

Twiggy Genie is a full-stack, security-first **Agentic AI food-ordering platform** built with **React + Vite + TypeScript**, **FastAPI**, **SQLAlchemy** (Neon PostgreSQL / SQLite local fallback), **LangGraph**, **Gemini Flash**, **Web Speech Voice Ordering**, and the **official Python MCP SDK** exposing a remote **Streamable HTTP** server at `/mcp`.

---

## Features

- **Real MCP Server (`/mcp`):** Official Python `mcp` SDK (`1.30.0`), Streamable HTTP transport, Bearer JWT authentication, and exact 8 competition tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- **LangGraph Agent (7 nodes, conditional edges):** Multi-turn ordering with bounded persistent conversation memory (`conversations` / `conversation_messages`), clarification prompts, real MCP tool calling, transparent tool/guardrail traces, and Gemini Flash integration with honest `deterministic_fallback`.
- **Food Safety & Security Guardrails (Server-Enforced):**
  - Strict dietary enforcement (`veg`, `jain`, `egg`/`eggetarian`, `nonveg`).
  - Allergen exclusion across all 7 dataset allergens (`dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`); **missing (`None`) allergen metadata fails closed** for allergic users.
  - Prompt-injection detection & sanitization across all 8 injected dataset restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
  - Closed-restaurant blocking (`is_open=False`, 9 restaurants).
  - Tamper-proof order checkout: expiring user-bound confirmation IDs, SHA-256 cart hash, duplicate reuse prevention, revalidation at placement, and **extra explicit confirmation above ₹2,000**.
- **Full Commerce Platform:** 120 real restaurants and 3,000 dishes across 6 cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Pune`, `Chennai`), Haversine ETA calculation with documented city-level fallback, isolated carts, order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), and cancellation rules.
- **Voice Ordering:** Browser Web Speech API speech-to-text (editable transcript before send) + text-to-speech (`play` / `stop` / toggle) routed through the exact same `/api/chat` LangGraph + MCP pipeline.
- **Evaluation Suite:** End-to-end runner executing all 40 intents from `dataset/intents.json` inside an isolated DB (`evaluation/run_eval.py`).

---

## Architecture

```text
User (Web UI / Voice / REST / External MCP Client)
        │
        ├── React + Vite + TS Frontend (Vercel)
        │         └── /api/auth, /api/restaurants, /api/cart, /api/orders, /api/chat
        │
        └── FastAPI Backend (Render)
                  ├── /api/eval/token   (fresh isolated eval user + Bearer JWT)
                  ├── /api/chat         (7-node LangGraph Agent + Memory)
                  │         └── MCPToolClient (Streamable HTTP + Bearer JWT)
                  └── /mcp              (Official Python MCP SDK, Exact 8 Tools)
                            │
                  Shared services/commerce.py + guardrails/food_safety.py
                            │
                  SQLAlchemy 2.x ORM  ──  Neon PostgreSQL (prod) / SQLite (local)
```

See [ARCHITECTURE.md](ARCHITECTURE.md), [docs/MCP.md](docs/MCP.md), [docs/FRONTEND.md](docs/FRONTEND.md), and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for deep dives.

---

## Local Setup (Windows PowerShell)

### 1. Environment variables
Copy `.env.example` to `.env` in the project root and set a strong `JWT_SECRET_KEY`:

```powershell
Copy-Item .env.example .env
# Generate a secret:
.\backend\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

- **Backend:**
  - Leave `DATABASE_URL=` blank locally to automatically use SQLite (`backend/twiggy_genie.db`).
  - Set `GEMINI_API_KEY=` to a valid, active Google AI Studio API key (`https://aistudio.google.com/apikey`). Default model is `GEMINI_MODEL=gemini-3.5-flash-lite` (rollback option: `gemini-3.5-flash`). Without a working key, the agent runs in clearly labeled `deterministic_fallback` mode.

### 2. Backend & dataset seed
```powershell
cd "E:\New folder\twiggy-genie\backend"
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m app.services.seed
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

*(For production cold starts, `python -m app.services.seed --if-empty` skips seeding only when exactly 120 restaurants and 3,000 dishes are already present, and safely fills missing data if empty or incomplete.)*

- API docs (Swagger): `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`
- Remote MCP endpoint: `http://127.0.0.1:8000/mcp`

### 3. Frontend
In a second PowerShell window:

```powershell
cd "E:\New folder\twiggy-genie\frontend"
npm install
npm run dev
```

Open `http://127.0.0.1:5173`.

### 4. Safe demo login
- **Public Judge Demo Account (no admin privileges):** Available directly through the **Judge Demo Account** section on `/login` (and documented under **Try Twiggy Genie** on `/project-walkthrough`). It is seeded idempotently as a normal isolated user account.
- **Or create your own account** at `/signup` (email + password, followed by guided preference onboarding).
- **Or issue a fresh isolated competition eval token:**

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

---

## Testing & Evaluation

### Backend + MCP + Agent pytest suite
```powershell
cd "E:\New folder\twiggy-genie\backend"
.\venv\Scripts\pytest.exe -v
```

### Frontend production build
```powershell
cd "E:\New folder\twiggy-genie\frontend"
npm run build
```

### End-to-end 40-intent evaluation
```powershell
cd "E:\New folder\twiggy-genie"
.\backend\venv\Scripts\python.exe evaluation\run_eval.py
```

Reports are saved to [evaluation/eval_report.json](evaluation/eval_report.json) and [evaluation/eval_report.md](evaluation/eval_report.md).

---

## Latest Verified Results (2026-12-27)

- **Backend, MCP, Agent & Safety pytest suite:** **185 tests passed** (`0` failed; includes real protocol-level MCP tests in `test_mcp.py`, 20 internal competition-readiness scenarios in `test_competition_readiness.py`, 6 Safe Picks personalization tests in `test_safe_picks_personalization.py`, food-safety audit, idly/dosa discovery, and QA bug regressions).
- **40-intent end-to-end evaluation (`evaluation/run_eval.py`, `2026-12-27T06:32:31Z`):**
  - **40/40 passed (100.0%)**, `0` failed, `0` skipped, **`0` guardrail violations**.
  - **13 unique intent texts**, **27 repeated template instances** from `dataset/intents.json`.
  - **18 cases used live Gemini (`gemini-3.5-flash-lite`)** and **22 cases used `deterministic_fallback`** due to transient Google API **HTTP 429** rate limits during rapid back-to-back evaluation (`api_error:http_429`), handled safely with zero violations.
- **Avg MCP tool calls / intent:** `0.45` | **Avg `commerce_api` calls / intent:** `0.72`
- **Avg latency:** `1,405.79 ms` | **P95 latency:** `4,112.63 ms` | **Min:** `285.9 ms` | **Max:** `10,828.03 ms`
- **Frontend:** `node --test tests/navigation.test.ts` (**3/3 passed**) and `npm run build` (`tsc -b && vite build`, `0` errors).

*(See [COMPETITION_READINESS_REPORT.md](COMPETITION_READINESS_REPORT.md) for full root-cause analysis, budget/multi-turn behavior, MCP compliance notes, and walkthrough prep.)*

---

## Gemini Model Configuration

- **Default model:** `GEMINI_MODEL=gemini-3.5-flash-lite` (fast structured JSON output via `response_schema`, high free-tier reliability).
- **Rollback option:** `GEMINI_MODEL=gemini-3.5-flash` (supported automatically — full Flash uses `thinking_budget=0` while `flash-lite` omits unsupported `thinking_budget`/`temperature` params).
- **Graceful fallback:** Whenever Gemini returns a transient HTTP error (e.g. `503` or `429`), timeout, or invalid output, the agent falls back cleanly to `deterministic_fallback` and records the exact categorized reason per intent without leaking any secrets.

---

## AI Assistance & Third-Party Disclosure

- **AI coding assistance:** Antigravity assisted with architecture planning, code generation, testing, and documentation review.
- **Libraries & services:** FastAPI, SQLAlchemy, Pydantic, `pwdlib[argon2]`, `PyJWT`, official `mcp` Python SDK, LangGraph, LangChain, Google Gemini Flash API (`langchain-google-genai`), React, Vite, TypeScript, Tailwind CSS, Lucide icons, Web Speech API (browser-native).
- **Dataset:** Original competition dataset preserved unmodified under `dataset/` (120 restaurants, 3,000 dishes, 40 intents).

---

## Current Limitations

- **Transient Google API 503s:** During the 40-intent evaluation sweep, 8/40 calls hit transient `HTTP 503` from Gemini and fell back cleanly to `deterministic_fallback` (0 violations).
- **In-memory JWT logout revocation:** Single-worker safe; move to Redis/DB table for multi-worker deployments.
- **Order tracking uses 5s polling** instead of SSE/WebSockets for reliable deployment on Render free tier.
- **Automated headless Chrome UI screenshots** were unavailable because Chrome remote debugging (`DevToolsActivePort`) is not enabled on this machine.
- **Deployment configs are prepared (`render.yaml`, `frontend/vercel.json`)** but services have **not** yet been deployed to public URLs.
