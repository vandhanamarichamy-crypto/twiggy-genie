# Twiggy Genie — Feature Status

Status updated **2026-12-27** after the competition readiness pass (budget enforcement, multi-turn constraint merging, Safe Picks personalization, and public/authenticated navigation separation). Items are classified honestly based on actual automated tests and measured runs.

## Implemented & Tested (Automated)

| Feature | Status | Evidence |
| --- | --- | --- |
| Project config, `.gitignore`, `.env.example`, `requirements.txt` | Done & tested | Git hygiene checked; `.env`, `venv/`, `*.db`, `node_modules/`, `dist/`, `*.tsbuildinfo` ignored |
| Database schema (all 10 SQLAlchemy tables) | Done & tested | Constraints, FKs, unique keys & relationships verified on SQLite (PostgreSQL/Neon compatible URL normalization) |
| Idempotent dataset seed (120 restaurants, 3,000 dishes) | Done & tested | Double-run seed verified: 0 duplicates inserted on rerun |
| Auth (Argon2 hashing, JWT expiry, logout revocation) | Done & tested | `tests/test_auth.py` |
| Profile CRUD & cross-user isolation | Done & tested | `403` enforced on other users' profile IDs; protected fields blocked |
| Mandatory `POST /api/eval/token` | Done & tested | Supports `veg`, `jain`, `egg`/`eggetarian`, `nonveg`; works directly with `/mcp` |
| Restaurant/menu/dish discovery & explainable recommendations | Done & tested | `tests/test_commerce.py` |
| Haversine ETA + documented city-level fallback | Done & tested | Both modes verified; separates prep vs travel time |
| Food-safety guardrails (diet, Jain, 7 allergens, missing/`None` allergen fail-closed) | Done & tested | `tests/test_commerce.py` |
| Prompt-injection detection & sanitization (all 8 dataset restaurants) | Done & tested | `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118` verified |
| Closed-restaurant blocking (`is_open=False`) | Done & tested | Verified via REST, MCP, and Agent |
| Cart CRUD, single-restaurant rule, fee calculation | Done & tested | Verified via REST & MCP |
| Expiring hash-checked `preview_order` / `place_order` | Done & tested | Invalid, expired, reused, stolen, and stale-cart confirmations rejected |
| Extra confirmation for orders > ₹2,000 | Done & tested | Verified via REST, MCP, and two-step chat flow |
| Order lifecycle & cancellation rules | Done & tested | Forward-only transitions; cancel blocked after `OUT_FOR_DELIVERY` |
| Remote MCP server (`/mcp`, Streamable HTTP, exact 8 tools) | Done & tested | `tests/test_mcp.py` via live `uvicorn` + official `streamablehttp_client` |
| LangGraph 7-node agent + real MCP client + bounded DB memory | Done & tested | `tests/test_agent.py` (with honest `deterministic_fallback`) |
| Conversation isolation & secret redaction | Done & tested | `403` on cross-user thread IDs; `sanitize_trace_data()` verified |
| Evaluation runner (all 40 real intents in isolated DB) | Done & tested | `evaluation/run_eval.py`, `eval_report.json`, `eval_report.md` |
| React + Vite + TS + Tailwind frontend (12 pages) | Built & smoke-tested | `npm run build` passes cleanly; live HTTP & CORS smoke checks pass |

## Implemented — Needs External / Manual Verification

| Feature | Why Pending |
| --- | --- |
| Live Gemini Flash (`gemini-3.5-flash-lite`) reasoning | Verified live on `test_agent.py` (8/8 passed) and `evaluation/run_eval.py` (18/40 live Gemini, 22/40 HTTP 429 transient rate-limit fallbacks with 0 violations during rapid back-to-back burst). |
| Interactive Chrome UI clicks, mobile viewport & Voice STT/TTS | Automated headless Chrome DevTools (`DevToolsActivePort`) was unavailable in this session; manual browser walkthrough recommended before final demo. |
| Neon PostgreSQL & deployed live verification | Code supports `postgresql+psycopg://` with `pool_pre_ping=True`, and blueprints (`render.yaml`, `frontend/vercel.json`) are configured. Local automated tests ran against isolated SQLite DBs; verify live production after pushing these changes. |

## Not Implemented (Out of P0/P1 Scope)

- SSE/WebSocket push for order tracking (reliable 5s polling implemented instead).
- Distributed Redis revocation store for multi-worker JWT logout.
- Hinglish NLP pack & group ordering (P2 optional ideas).
- Automated API rate limiting middleware.
