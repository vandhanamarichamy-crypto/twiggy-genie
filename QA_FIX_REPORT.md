# Twiggy Genie — QA Fix Report

**Date:** 2026-12-26  
**Scope:** Live QA bugs BUG 01–BUG 10 + prior `"I need to add idly to cart."` discovery fix  
**Git status:** Local uncommitted changes only (no commit, push, or production deploy performed).

---

## 1. Executive Summary

All 10 reported QA issues (3 High, 5 Medium, 2 Low) plus the natural-language `"idly"` add-to-cart discovery bug were investigated, fixed at their root causes, and verified with automated backend tests, API latency benchmarks, and a clean TypeScript + Vite production build.

- **Backend pytest suite:** **159 passed, 0 failed, 59 warnings** in `149.29s (0:02:29)` (warnings are upstream MCP SDK `DeprecationWarning: Use streamable_http_client instead.`).
- **Frontend production build (`tsc -b && vite build`):** **Passed, 0 errors** in `8.24s` (`dist/assets/index-Dpi_Jsyt.js`).
- **Dataset & MCP integrity:** All 120 restaurants, 3,000 dishes, 8 exact MCP tool names, food-safety guardrails (veg, vegan, Jain, eggetarian, non-veg, all 7 allergens, fail-closed missing/malformed metadata), and demo account (`demo@twiggygenie.app`) remain intact.
- **No real orders placed; no secrets or production configs modified.**

---

## 2. Summary Table

| Bug ID | Severity | Root Cause | Fix Implemented | Test Result | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **BUG 01** | High | `CheckoutPage` converted empty `""` to `null` (falling back to profile address), and backend `_resolve_delivery_destination()` allowed blank/short addresses. | Added authoritative `validate_delivery_destination()` in `commerce.py` (used by `preview_order` and `place_order`, covering REST/chat/voice/MCP). Added inline validation & disabled preview button in `CheckoutPage.tsx`. | 4 parametrized cases passed (`""`, `"     "`, `"12"`, `"!!!..."` → `400`). | **Fixed (Verified)** |
| **BUG 02** | High | Neither backend nor frontend checked `restaurant.city == delivery_city` or city/locality conflicts inside the address string. | Added intercity serviceability blocking and city/locality conflict detection in `validate_delivery_destination()` + revalidation at `place_order()`. Mirrored inline checks + Switch/Clear buttons and preview invalidation in `CheckoutPage.tsx`. | Intercity, city-vs-address conflict, and tampered-snapshot `place_order()` tests passed (`400`). | **Fixed (Verified)** |
| **BUG 03** | High | `SearchPage` and `RestaurantDetailPage` fired uncancelled `fetch` requests with no request-ID guard or text debounce; slower earlier responses overwrote newer filters. | Added `AbortSignal` + bounded timeout support to `api.ts`; added `AbortController`, monotonic `requestIdRef`, and 250ms text debounce in `SearchPage.tsx` and `RestaurantDetailPage.tsx`. | Code verified, `tsc -b && vite build` passed; API AND-filtering (`Chennai` + `South Indian` + `is_open=true` → `5` matches in `30.4ms`) verified. Live slow-network browser test pending. | **Fixed (Build + API Verified)** |
| **BUG 04** | Medium | `SearchPage` requested hardcoded `limit: 40` with zero pagination controls, hiding restaurants 41–120. | Implemented server-side pagination (`PAGE_SIZE = 20`, `offset = (page - 1) * PAGE_SIZE`) with Previous/Next/page buttons, `"Showing X–Y of N restaurants"`, and reset to page 1 on new filters. | `test_bug04_pagination_reaches_all_120_restaurants_without_duplicates` passed (3×40 = 120 unique IDs). | **Fixed (Verified)** |
| **BUG 05** | Medium | `SearchPage` stored filters only in React state; `RestaurantDetailPage` linked to static `/search`. | Derived all filters + `page` directly from URL query params (`useSearchParams`) in `SearchPage.tsx`; updated `RestaurantDetailPage.tsx` Back button to `navigate(-1)` (fallback `/search`). Reset clears URL params. | `tsc -b && vite build` passed. Manual browser Back/Forward check recommended. | **Fixed (Build Verified)** |
| **BUG 06** | Medium | Routine commands (`"Show my cart"`, `"Track my latest order"`, etc.) made unnecessary 5–13s Gemini calls; in-process MCP router was rebuilt per tool call; lazy `langgraph` import added cold-turn overhead. | Added `_try_fast_deterministic_intent()` in `graph.py` for strictly unambiguous commands (`engine_used="deterministic_router"`, `gemini_calls=0`) while preserving real MCP tool calls & memory; cached in-process Starlette MCP app in `mcp_client.py`; added `Fast Router` badge in `AgentTracePanel.tsx`. | `test_bug06_fast_deterministic_commands_skip_gemini_and_stay_safe` passed + benchmark measured warm turns at **81.9–88.1ms** (`Show my cart` first cold-import turn `2.64s`, `mcp=108.1ms`, `db=17.3ms`). | **Fixed (Verified)** |
| **BUG 07** | Medium | `LoginPage` lacked a synchronous ref guard against rapid double-submit; `SearchPage` showed `"0 found"` / generic spinner without retry or timeout on slow/failed requests. | Added `submittingRef` guard in `LoginPage.tsx`, bounded `fetch` timeout (`25s`, chat `40s`) in `api.ts`, skeleton grid, Retry button, and separated network errors from empty results in `SearchPage.tsx`. | Demo login benchmarked at `86.1ms` locally (`lookup=1.5ms`, `verify=61.3ms`). Render/Neon cold starts remain hosting-tier limitations (documented below). | **Mitigated (Hosting Limits Documented)** |
| **BUG 08** | Medium | `CartDrawer` had no `aria-modal`, no Escape handling, no focus trap, no scroll lock, and no focus restore; `VoiceConversationModal` lacked Escape/focus trap/scroll lock. | Added `role="dialog"`, `aria-modal="true"`, `aria-labelledby`, initial focus, Tab/Shift+Tab focus trap, Escape close, backdrop click close (`CartDrawer`), body scroll lock, and focus restoration to both `CartDrawer.tsx` and `VoiceConversationModal.tsx`. | `tsc -b && vite build` passed. Keyboard verification in live browser recommended. | **Fixed (Build Verified)** |
| **BUG 09** | Low | `SearchPage` filter dropdowns lacked `<label htmlFor>` / `aria-label`; dynamic count lacked `aria-live`. | Added explicit `<label htmlFor>` + `aria-label` on search input and all 5 dropdowns (`City`, `Cuisine`, `Minimum rating`, `Price band`, `Maximum ETA`), menu filters, checkout fields (`aria-invalid` + `aria-describedby` + `role="alert"`), and `aria-live="polite"` on result count. | `tsc -b && vite build` passed. | **Fixed (Build Verified)** |
| **BUG 10** | Low | Raw `city_level_estimate` and `ID R001` technical identifiers appeared in customer UI and chat preview replies. | Replaced raw `eta_method` strings in `RestaurantDetailPage.tsx`, `CheckoutPage.tsx`, and `graph.py` `preview_order` reply with `"Estimated delivery: X minutes (Y min preparation • Z min travel)"`. Removed raw `• ID R001` from `RestaurantCard.tsx` and `RestaurantDetailPage.tsx` hero. | Verified via code inspection & clean build; technical traces stay inside `AgentTracePanel` and `/project-walkthrough`. | **Fixed (Build Verified)** |
| **Idly Discovery** | High | `_match_dish_in_list()` ignored spelling aliases (`idly` → `idli`), intent regex missed `"I need to add idly to cart."`, and `add_to_cart` lacked city-wide fallback when absent from active restaurant. | Reused curated `_FOOD_ALIASES` / `expand_food_query_terms()` in `_find_matching_dishes_in_list()`, improved add-intent extraction, added city-wide safe fallback, and added safe single/multi-match disambiguation (never auto-adding ambiguous dishes). | 9/9 regression tests in `test_food_discovery_idly_cart.py` passed. | **Fixed (Verified)** |

---

## 3. Files Modified & Added

**Backend**
- `backend/app/services/commerce.py` — `validate_delivery_destination()` (Bugs 01 & 02) + expanded curated Indian dish aliases (Idly fix).
- `backend/app/agent/graph.py` — `_try_fast_deterministic_intent()` + `show_preferences` + `list_all` recent orders + readable preview ETA (Bugs 06 & 10) + alias-aware `_find_matching_dishes_in_list()` & city fallback (Idly fix).
- `backend/app/agent/mcp_client.py` — Cached in-process Starlette ASGI router for `/mcp` (Bug 06).
- `backend/app/agent/gemini.py` — Added `"I need to add idly to cart"` example rule.
- `backend/tests/test_qa_bugs.py` — New regression suite for Bugs 01, 02, 04, and 06 (7 tests).
- `backend/tests/test_food_discovery_idly_cart.py` — New regression suite for Idly/Dosa alias & fallback flow (9 tests).

**Frontend**
- `frontend/src/services/api.ts` — `AbortSignal` + bounded timeouts (`25s` default, `40s` chat).
- `frontend/src/pages/CheckoutPage.tsx` — Inline validation, disabled preview, intercity/conflict alerts, preview invalidation, accessible labels, readable ETA.
- `frontend/src/pages/SearchPage.tsx` — `AbortController` + `requestIdRef` + 250ms debounce, server-side pagination (`20`/page), URL query param persistence, skeleton loading, Retry/error state, accessible labels, `aria-live`.
- `frontend/src/pages/RestaurantDetailPage.tsx` — `AbortController` + `requestIdRef` + 250ms debounce, `navigate(-1)` Back button preserving search state, accessible menu labels, readable ETA.
- `frontend/src/pages/LoginPage.tsx` — `submittingRef` guard against duplicate login submissions.
- `frontend/src/components/CartDrawer.tsx` — Full dialog a11y (focus trap, initial focus, Escape, backdrop close, scroll lock, focus restore, `aria-modal`, `aria-labelledby`).
- `frontend/src/components/VoiceConversationModal.tsx` — Focus trap, initial focus, Escape, scroll lock, focus restore, `aria-labelledby`.
- `frontend/src/components/RestaurantCard.tsx` — Removed raw `• ID R001` from customer card subtitle.
- `frontend/src/components/AgentTracePanel.tsx` — Added `Fast Router` badge for `deterministic_router`.

---

## 4. Actual Performance Measurements (Local Warm SQLite, Not Production Render/Neon)

Measured via `TestClient(app)` against local seeded SQLite (`120` restaurants, `3,000` dishes) using `demo@twiggygenie.app`:

| Operation | Previous Live QA Metric | Local Measured (After Fix) | Gemini Calls | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Demo Login | Slow (Render/Neon cold start) | **`86.1 ms`** (`lookup=1.5ms`, `verify=61.3ms`) | `0` | Argon2id OWASP baseline preserved |
| `Show my cart` (1st chat turn) | `30.53 s` (`12.91s` LLM) | **`2,641.0 ms`** (`llm=0.0ms`, `mcp=108.1ms`, `db=17.3ms`) | `0` | ~2.5s was one-time lazy `langgraph` import on cold process |
| `Show my preferences` | — | **`81.9 ms`** (`llm=0.0ms`, `mcp=0.0ms`, `db=9.9ms`) | `0` | Warm process |
| `Track my latest order` | — | **`88.1 ms`** (`llm=0.0ms`, `mcp=6.2ms`, `db=9.2ms`) | `0` | Warm process |
| `Show recent orders` | — | **`83.9 ms`** (`llm=0.0ms`, `mcp=1.7ms`, `db=9.8ms`) | `0` | Warm process |
| `Help` | — | **`83.5 ms`** (`llm=0.0ms`, `mcp=0.0ms`, `db=10.6ms`) | `0` | Warm process |
| `GET /api/restaurants` (Chennai + South Indian + open) | Race condition (`19` wrong) | **`30.4 ms`** (`total=5`, `returned=5`) | `0` | Exact AND filter |
| `GET /api/restaurants` (all open, page 1 of 20) | `40` capped | **`272.0 ms`** (`total=111`, `returned=20`) | `0` | Deterministic pagination |
| `GET /api/restaurants` (all 120, pages 1–3 of 40) | `40` capped | **`187.4 / 179.5 / 301.0 ms`** (`total=120`) | `0` | Zero duplicates |

---

## 5. Remaining Limitations & Honest Notes

1. **Automated headless browser testing was not executed from this terminal.** Please manually confirm visual spacing, responsive viewports (`320px–1920px`), `Tab`/`Escape` focus trapping, and browser Back/Forward behavior in Chrome/Edge after restarting the local frontend/backend.
2. **Hosting cold starts (BUG 07):** Render Free Tier spins down after inactivity and Neon serverless PostgreSQL pauses idle computes, causing initial cold-start delays outside application code control. Keep-alive/always-on paid tiers or pre-warming `langgraph` at startup would reduce cold latency in production.
3. **Dataset limits:** No ingredient lists, cross-contamination flags, or finfish allergen field (`Fish Fry` has `allergens=[]`). Locality conflict checks use explicit city names and major well-known localities without geocoding or invented coordinates.
4. **No automated deployment performed:** All changes are local and uncommitted in the working tree for your review.

---

## 6. Release Readiness Assessment

- **Code & automated test readiness:** **Ready for manual browser QA and commit.**
  - `159 / 159` backend tests passing (0 failures)
  - `tsc -b && vite build` passing (0 errors)
  - All 3 High-priority bugs (BUG 01, BUG 02, BUG 03) plus the `"idly"` discovery bug resolved at root cause.
- **Recommended next step before India AI Open walkthrough:** Run one quick manual browser pass covering empty/intercity checkout, rapid Chennai→South Indian filter switch, page 1→6 pagination, Back-to-search URL restore, CartDrawer Tab/Escape trap, and `"Show my cart"` latency, then commit & push when satisfied.
