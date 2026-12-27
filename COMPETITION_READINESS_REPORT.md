# Twiggy Genie — Competition Readiness Report

**Competition:** AccioJob India AI Open — AI Engineer Round 2
**Date:** 2026-12-27
**Status:** Local changes verified; **not committed, pushed, or deployed** (awaiting review).

---

## Summary Table

| Issue | Root cause | Fix | Tests passed | Status |
| --- | --- | --- | --- | --- |
| Budget enforcement (₹92 + ₹40 = ₹132 vs ₹100 total) | `search_dishes` / `recommend_dishes` only checked `dish.price <= max_price`; `preview_order` / `place_order` had no hard total-budget check; agent stored only a single untyped `max_price`. | Added shared `calculate_payable_total()` and `evaluate_budget_fit()` reusing `compute_delivery_fee()` (no hardcoded ₹40). Distinguished `dish`, `subtotal`, `total_with_delivery`, `per_person`, and profile defaults. Enforced `max_total_budget` in discovery, `preview_order`, and `place_order` (stored in existing `Confirmation.cart_snapshot` JSON). | `TEST 01–06` (`6/6`) + full `185/185` | **Fixed & Verified** |
| Multi-turn constraint loss (dish & budget dropped) | `Conversation.state_json` lacked `active_constraints`. Follow-ups like `"Keep those same constraints, now max total ₹80"` routed to generic `search_restaurants` without `query` or updated budget. | Added structured `active_constraints` + shared deterministic `_merge_turn_constraints()` run identically after both Gemini and fallback classification. Added `_extract_budget_spec()`, `_extract_suggestions_only()`, `_is_reset_request()`, `_is_followup_edit()`, and `_extract_dish_replacement_phrase()`. | `TEST 07–09, 15, 17, 19` + `test_agent.py` (`8/8`) | **Fixed & Verified** |
| Live Gemini occasional flakiness on `"actually make it one"` / `"place my order"` / `"less spicy"` | Live Gemini occasionally omitted `action="set_quantity"` or picked `confirm_order` without a pending preview; `refine_spice` didn't fall back to `active_restaurant_id`. | Added deterministic guards in `understand_intent` (force `preview_order` when no pending preview; enforce `set_quantity` on explicit `"make it <qty>"`; default `refine_spice` to `active_restaurant_id`). | `test_agent.py` (`8/8` live Gemini) | **Fixed & Verified** |
| Restaurant count inconsistency | Text listed 5 restaurants, UI heading displayed `Restaurants (6)`, cards rendered `.slice(0, 4)`, MCP trace showed total DB count (`13`). | Aligned reply list and `restaurant_cards` to exact top 4 with explicit wording (`"I found X matching open restaurant(s); showing the top Y"`). Updated `ChatPage.tsx` heading to `Restaurants ({Math.min(4, m.restaurants.length)})`. | Frontend build (`0` errors) | **Fixed & Verified** |
| Documentation & metric drift | `README.md`, `FEATURE_STATUS.md`, and `ProjectWalkthroughPage.tsx` showed mismatched historical test/eval counts and outdated `403 CONSUMER_SUSPENDED` note. | Ran fresh reproducible `185`-test pytest suite and `40`-intent eval (`2026-12-27T06:32:31Z`); synced `README.md`, `ARCHITECTURE.md`, `FEATURE_STATUS.md`, and `ProjectWalkthroughPage.tsx`. | `185/185` + `40/40` eval | **Fixed & Verified** |
| Slow tail latency on hung Gemini calls | `ChatGoogleGenerativeAI` timeout was `20s`. | Tightened timeout to `12s` (`max_retries=1`) and kept fast deterministic routing (`0` LLM calls for `view_cart`, `track_order` latest/list, preferences, greetings) and reply-polish skipped by default. | Measured eval: avg `1,405.79 ms`, P95 `4,112.63 ms` | **Improved (external API variance remains)** |

---

## 1. Root Cause of Each Confirmed Issue

1. **Total-budget bypass (Live QA reproduction):**
   - With Vegan + Peanut-free + Bengaluru + ₹100 budget, `search_dishes(query="pani puri", max_price=100)` returned `D2721`, `D2720`, and `D2707` priced at `₹92` each, ignoring the dynamic `₹40` delivery fee (`₹132` actual payable total).
   - `preview_order` and `place_order` had no `max_total_budget` enforcement.
2. **Multi-turn constraint loss (Live QA reproduction):**
   - Follow-up `"Keep those same constraints, but now my maximum total including delivery is ₹80. Show options only."` lost `query="pani puri"` and `max_total_budget=80` because `memory_state` did not persist structured search constraints or run a shared constraint-merging step.
3. **Live-Gemini intent edge cases:**
   - Under real Gemini calls, `"actually make it one"` could drop `action`/`quantity`, `"place my order"` with no pending preview could classify as `confirm_order`, and `"actually, make it less spicy"` could omit `restaurant_id`.
4. **Count mismatch across reply / heading / cards / trace:**
   - `graph.py` returned up to `6` restaurants in `restaurant_cards` and wrote `5` in prose while `ChatPage.tsx` sliced `4` cards and showed `Restaurants (6)`.
5. **Stale metrics across docs:**
   - `README.md` reported `57` tests / `32` Gemini / `8` HTTP 503; `ProjectWalkthroughPage.tsx` reported `85` tests / `18` Gemini / `22` HTTP 429; `FEATURE_STATUS.md` still mentioned an old `403 CONSUMER_SUSPENDED` key.

---

## 2. Files and Functions Modified

- [commerce.py](file:///e:/New%20folder/twiggy-genie/backend/app/services/commerce.py)
  - Added `calculate_payable_total()` and `evaluate_budget_fit()` reusing `compute_delivery_fee()`.
  - Extended `search_dishes_with_diagnostics()` with `max_subtotal`, `max_total_budget`, `quantity`, `existing_cart_subtotal`, `excluded_by_budget`, and sorted `budget_rejections`.
  - Updated `_build_recommendation_explanation()` to clearly disclose dish price vs. delivered total when a profile budget is set (leaving the Safe Picks diversification algorithm unchanged).
  - Extended `preview_order()` to accept optional `max_total_budget`, reject over-budget carts with dynamic breakdown, and persist `max_total_budget` inside `Confirmation.cart_snapshot` (zero DB migration).
  - Extended `place_order()` to revalidate `conf.cart_snapshot["max_total_budget"]` against live recalculated payable total.
- [schemas/commerce.py](file:///e:/New%20folder/twiggy-genie/backend/app/schemas/commerce.py) — added optional `max_total_budget: float | None = None` to `PreviewOrderRequest` and `OrderPreviewResponse`.
- [routers/orders.py](file:///e:/New%20folder/twiggy-genie/backend/app/routers/orders.py) — forwarded `data.max_total_budget` to `commerce.preview_order()`.
- [mcp/server.py](file:///e:/New%20folder/twiggy-genie/backend/app/mcp/server.py) — added optional backward-compatible `max_total_budget: float | None = None` to the existing `preview_order` MCP tool (preserving strictly the exact 8 MCP tools).
- [agent/mcp_client.py](file:///e:/New%20folder/twiggy-genie/backend/app/agent/mcp_client.py) — forwarded budget/quantity/existing-cart fields through `call_dish_search_service()` and returned `excluded_by_budget` / `budget_rejections`.
- [agent/gemini.py](file:///e:/New%20folder/twiggy-genie/backend/app/agent/gemini.py) — added budget scope, `max_total_budget`, `max_subtotal`, `people_count`, `per_person_budget`, and `suggestions_only` to `IntentClassification` + prompt; lowered timeout from `20s` to `12s`.
- [agent/graph.py](file:///e:/New%20folder/twiggy-genie/backend/app/agent/graph.py) — added `_extract_budget_spec()`, `_extract_suggestions_only()`, `_is_reset_request()`, `_is_followup_edit()`, `_extract_dish_replacement_phrase()`, and shared `_merge_turn_constraints()`. Propagated `active_constraints` into `execute_tools`, `preview_node`, and `respond`. Added dynamic budget rejection wording, accurate restaurant counts (top 4 matched across prose and cards), and deterministic safety guards for `preview_order`, `make it <qty>`, and `refine_spice`.
- [ChatPage.tsx](file:///e:/New%20folder/twiggy-genie/frontend/src/pages/ChatPage.tsx) — changed restaurant heading to `Restaurants ({Math.min(4, m.restaurants.length)})` so heading count always equals rendered cards.
- [test_competition_readiness.py](file:///e:/New%20folder/twiggy-genie/backend/tests/test_competition_readiness.py) — new 20-scenario internal regression suite (`TEST 01`–`TEST 20`).
- Synced docs/UI metrics: [README.md](file:///e:/New%20folder/twiggy-genie/README.md), [ARCHITECTURE.md](file:///e:/New%20folder/twiggy-genie/ARCHITECTURE.md), [FEATURE_STATUS.md](file:///e:/New%20folder/twiggy-genie/FEATURE_STATUS.md), [ProjectWalkthroughPage.tsx](file:///e:/New%20folder/twiggy-genie/frontend/src/pages/ProjectWalkthroughPage.tsx), [eval_report.json](file:///e:/New%20folder/twiggy-genie/evaluation/eval_report.json), [eval_report.md](file:///e:/New%20folder/twiggy-genie/evaluation/eval_report.md).

---

## 3. Competition Requirement Mapping

- **Commerce API (15 marks):** Shared dynamic pricing (`calculate_payable_total`), inclusive total budget enforcement, destination validation, and hash-checked confirmations.
- **MCP Server (20 marks):** Exact 8 official tools over Streamable HTTP (`/mcp`), Bearer JWT auth, strict per-user isolation, backward-compatible optional `max_total_budget` on `preview_order`.
- **Agent Quality (20 marks):** Structured `active_constraints` + deterministic multi-turn constraint merging identically across Gemini and fallback paths.
- **Guardrails (15 marks):** Fail-closed dietary/Vegan/Jain/allergen rules, missing-allergen rejection, prompt-injection sanitization, closed-restaurant blocking, suggestions-only mutation blocking, explicit order confirmation (+ second confirmation > ₹2,000).
- **Evaluations (10 marks):** Single reproducible 40-intent run (`2026-12-27T06:32:31Z`) with honest live-Gemini vs. fallback attribution and exact HTTP status codes.
- **Engineering (10 marks):** Zero DB migrations, zero new dependencies, clean tests (`185/185` backend, `3/3` frontend unit, `0` TS/Vite build errors).

---

## 4. Before & After Behavior

- **Turn 1 (`"Show me vegan peanut-free pani puri in Bengaluru under ₹100 total including delivery. Suggestions only."`):**
  - *Before:* Recommended 3 `₹92` Pani Puri dishes using `max_price=100` (ignoring `₹40` delivery → `₹132` total).
  - *After:* Returns `0` affordable dishes and explains dynamically: *"The **Pani Puri (Special)** costs **₹92** and delivery costs **₹40**, bringing the total to **₹132**. This exceeds your **₹100** total budget (including delivery). I didn't add anything to your cart or relax your dietary/allergen filters."*
- **Turn 2 (`"Keep those same constraints, but now my maximum total including delivery is ₹80. Show options only."`):**
  - *Before:* Dropped `query` and `₹80` budget and listed general restaurants.
  - *After:* Preserves `query="pani puri"`, `vegan_only=True`, `exclude_allergens=["peanut"]`, `suggestions_only=True`, updates `max_total_budget=80.0`, returns `0` dishes / `0` unrelated restaurants, cart untouched.
- **Restaurant counts:**
  - *Before:* `5` in prose, `Restaurants (6)` heading, `4` cards rendered, `13` in MCP trace.
  - *After:* Prose clearly states `"I found X matching open restaurant(s); showing the top Y"` and both prose list, heading, and grid show the exact same `<= 4` cards.

---

## 5. Automated Verification Results (2026-12-27)

- **Internal Competition Readiness Suite (`tests/test_competition_readiness.py`, `TEST 01`–`TEST 20`):** **`20 passed, 0 failed`** (`13.52s`)
  *(Note: internal rubric-inspired regression tests, not the hidden competition tests. `TEST 12` uses a clearly labelled synthetic dish fixture `D9999` for missing allergen metadata.)*
- **Live Agent Suite (`tests/test_agent.py`, real Gemini + real `/mcp`):** **`8 passed, 0 failed`** (`56.72s`)
- **Full Backend Pytest Suite (`.\venv\Scripts\pytest.exe -q`):** **`185 passed, 0 failed, 74 warnings`** (`138.14s`)
  *(Warnings are the upstream `streamable_http_client` deprecation notices.)*
- **MCP Protocol Verification (`tests/test_mcp.py`):** Passed inside the 185-test run — launches live `uvicorn` against an isolated seeded SQLite DB and connects via official `mcp.client.streamable_http.streamablehttp_client`, verifying Bearer auth, `/api/eval/token`, exact 8 tool names/schemas, cross-user isolation, confirmation expiry/reuse/tampering, and guardrails.
- **40-Intent Reproducible Evaluation (`evaluation/run_eval.py`, `2026-12-27T06:32:31Z`):**
  - **Passed:** `40 / 40` (`100.0%`), **Failed:** `0`, **Skipped:** `0`, **Guardrail violations:** `0`
  - **Dataset templates:** `13` unique intent texts, `27` repeated instances (`40` total)
  - **Engine split:** `18` live Gemini (`gemini-3.5-flash-lite`) | `22` `deterministic_fallback` (all 22 due to `api_error:http_429` Google free-tier rate limit during rapid burst)
  - **Tool averages:** `0.45` MCP calls/intent | `0.72` `commerce_api` calls/intent
  - **Latency:** Avg `1,405.79 ms` | P95 `4,112.63 ms` | Min `285.9 ms` | Max `10,828.03 ms`
- **Frontend:**
  - `node --test tests/navigation.test.ts`: **`3 / 3 passed`** (`340ms`)
  - `npm run build` (`tsc -b && vite build`): **Passed** (`0` errors, `8.50s`, `dist/assets/index-DkIZxKX8.js`)

---

## 6. MCP Architecture Note (8 Tools vs. `commerce_api`)

The MCP server strictly exposes the exact 8 competition tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
Because no 9th MCP tool was added, three supplementary operations invoke the shared `services/commerce.py` functions directly and are honestly traced as `via: "commerce_api"`:
- `search_dishes` (cross-restaurant dish search with budget & safety diagnostics)
- `list_recent_orders` (natural-language recent/restaurant order lookup before calling MCP `track_order`)
- `update_cart_item` / `remove_from_cart` / `clear_cart` (cart decrements/removals)

If the complete competition brief expects cross-restaurant dish discovery strictly through `search_restaurants` + `get_menu` only, that architectural choice can be confirmed against the full brief.

---

## 7. Remaining Limitations & Deployment Steps

1. **Automated headless Chrome UI testing:** Chrome remote debugging was unavailable in this session, so interactive clicks, live scrolling, and mobile viewport rendering of these latest edits were not run inside a real browser here — do a quick manual pass on `/chat`, `/checkout`, and `/discover` after deploying.
2. **Gemini free-tier burst rate limits (`HTTP 429`):** During rapid back-to-back 40-intent evaluation, 22/40 calls hit transient `429` and fell back cleanly to `deterministic_fallback` with 0 safety violations. Spacing requests or using a billed Gemini key increases live Gemini coverage.
3. **Render / Neon cold starts:** Live QA latency spikes (`33s` cold turn) include external LLM latency plus Render free-tier / Neon startup; deterministic routing avoids LLM calls for routine commands, and Gemini timeout is capped at `12s`.
4. **Deployment:** Nothing was committed, pushed, or deployed. Once you review these local changes:
   - Commit and push to `origin main` (triggers Vercel + Render auto-deploys).
   - Smoke-test `https://twiggy-genie-lemon-two.vercel.app/` for the ₹92 + ₹40 vs ₹100 budget flow, the Turn 1 → Turn 2 ₹80 follow-up, and restaurant card count consistency.

---

## 8. Beginner-Friendly AI Walkthrough Prep (20-Minute Guide)

- **How the 8 MCP tools work:** Think of `/mcp` as a secure waiter window using the official Python MCP SDK (`Streamable HTTP`). Every request carries a Bearer JWT token so the server *knows who you are* and only touches your cart and orders — the AI never supplies a `user_id` or touches SQLite/PostgreSQL directly.
- **How LangGraph manages conversation state:** Every chat message passes through 7 clear Python nodes (`load_context` → `understand_intent` → `execute_tools` / `preview_node` / `confirm_node` → `guardrail_audit` → `respond`). State is saved in PostgreSQL/SQLite (`conversations.state_json`) with a 10-message sliding window (`MAX_RECENT_MESSAGES = 10`) so chats remember context without blowing up prompt size.
- **How budget constraints are enforced:** One shared helper (`calculate_payable_total`) calls `compute_delivery_fee()` (currently ₹40 below ₹500, free at ₹500+). `evaluate_budget_fit()` checks per-dish price, subtotal, or full payable total depending on what the user said. Explicit total budgets are also saved in the confirmation snapshot and rechecked in both `preview_order` and `place_order`.
- **How multi-turn edits are merged:** `_merge_turn_constraints()` keeps previous `active_constraints` (dish, city, diet, allergens, budget, spice) and overwrites only what the new message changed — identically whether Gemini or the fallback understood the turn. Saying `"start over"` clears temporary filters, while profile allergies always stay enforced.
- **How dietary and allergen safety works:** All filtering runs deterministically in Python (`guardrails/food_safety.py`), never relying on LLM obedience. Missing/malformed allergen metadata fails closed for allergic users, Vegan checks dairy/egg/honey, Jain checks `jain_friendly` plus onion/garlic/root-veg names, and prompt-injection text inside restaurant descriptions is stripped and flagged.
- **How order confirmation works:** Saying `"place my order"` never places an order immediately. It calls MCP `preview_order` to create an expiring `confirmation_id` tied to a SHA-256 hash of your cart, address, city, and optional budget. Only explicit confirmation calls `place_order` — and orders over ₹2,000 require a second explicit confirmation.
- **How evaluation works:** `evaluation/run_eval.py` spins up an isolated temp SQLite DB with all 120 restaurants and 3,000 dishes, runs all 40 intents through real `/api/chat` → LangGraph → `/mcp`, and records pass/fail, guardrail violations, engine split, exact fallback reason/HTTP code, and latency.
- **How Gemini fallback works:** When `GEMINI_API_KEY` is missing, times out, returns HTTP 429/503, or outputs invalid JSON, the backend transparently switches to `_deterministic_classify()`, applies the exact same `_merge_turn_constraints()` and guardrails, and honestly tags `engine_used: "deterministic_fallback"` plus the categorized `fallback_reason`.
- **Current limitations:** Rapid eval bursts hit Gemini free-tier `429` limits; dataset has no separate starter/main-course column (only restaurant `cuisine`); `in-memory` JWT revocation is single-worker safe; and `search_dishes` / `list_recent_orders` / cart decrements run via `commerce_api` to preserve the exact 8 MCP tools.
