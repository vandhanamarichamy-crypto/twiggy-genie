# Twiggy Genie — Architecture Guide

This document explains how Twiggy Genie is structured from UI/chat down to PostgreSQL/SQLite, with a special focus on the **MCP server**, **guardrails**, **order confirmation safety**, and **LangGraph agent**.

---

## 1. High-Level System Architecture

```text
                       USER (Web Chat / Voice / REST)
                                   |
                        FastAPI Backend (`main.py`)
         +-------------------------+-------------------------+
         |                         |                         |
   REST Commerce API         AI Agent API            Remote MCP Server
  /api/restaurants          /api/chat                    /mcp
  /api/cart                 /api/conversations      (Streamable HTTP)
  /api/orders                                       Bearer JWT Auth
  /api/eval/token                  |                Exact 8 Tools
         |                  LangGraph Agent                  |
         |                  (7 nodes, edges)                 |
         |                         |                         |
         |                   MCPToolClient ------------------+
         |                   (Bearer JWT)
         +-------------------------+
                                   |
                      Shared `services/commerce.py`
                    + `guardrails/food_safety.py`
                      + `services/eta.py`
                                   |
                       SQLAlchemy 2.x ORM
                      PostgreSQL (Neon) / SQLite (local)
```

Key architectural rule: **The LLM never accesses the database directly.** Every catalog, cart, preview, order, tracking, and cancellation operation flows through authenticated, guardrail-enforced Python code.

---

## 2. LangGraph Agent Workflow (Phase 6)

Implemented in [graph.py](file:///e:/New%20folder/twiggy-genie/backend/app/agent/graph.py) using `langgraph.graph.StateGraph(GenieState)`:

```mermaid
flowchart TD
    START([User Message]) --> LC[load_context]
    LC --> UI[understand_intent]
    UI -->|"clarify / greeting / injection / decline"| GA[guardrail_audit]
    UI -->|"search / menu / add / modify / view / track / cancel"| ET[execute_tools]
    UI -->|"preview_order"| PN[preview_node]
    UI -->|"confirm_order / confirm_high_value_order"| CN[confirm_node]
    ET --> GA
    PN --> GA
    CN --> GA
    GA --> RP[respond]
    RP --> END([Structured ChatResponse + Traces])
```

### The 7 Nodes (Plain English)
1. **`load_context`**: Cleans the incoming message and screens for prompt-injection phrasing before the LLM even sees it.
2. **`understand_intent`**: Uses **Gemini Flash** (when `GEMINI_API_KEY` is configured and reachable) or the clearly-labeled **`deterministic_fallback`** classifier to determine user intent, extract entities (city, cuisine, dish, budget, spice, IDs), and spot ambiguous requests that need clarification.
3. **`execute_tools`**: Invokes real tools through `MCPToolClient` (Streamable HTTP + Bearer JWT) for `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `track_order`, and `cancel_order`.
   - For **decreasing quantities / removing items / clearing cart** (not part of the exact 8 competition MCP tools), it calls the authenticated backend `commerce` helper and labels the trace honestly as `via: "commerce_api"`.
4. **`preview_node`**: Calls MCP `preview_order`, persists `pending_confirmation_id` and `awaiting_confirmation_stage` in conversation memory, and **never** calls `place_order`.
5. **`confirm_node`**:
   - Rejects confirmation if no pending preview exists.
   - If total **> ₹2,000** and only the first confirmation arrived, upgrades stage to `high_value_final` and asks for explicit second confirmation.
   - Calls MCP `place_order` only after the required explicit confirmation(s).
6. **`guardrail_audit`**: Cleans up declined confirmations and records safety/injection events.
7. **`respond`**: Formats a grounded natural-language reply using only verified tool results (optionally polished by Gemini Flash when Gemini is active — never inventing dishes, ratings, prices, or unconfirmed successes).

---

## 3. Conversation Memory (`memory.py`)

- Persisted in `conversations` and `conversation_messages` tables.
- Strictly isolated by `user_id` (accessing or continuing another user's `conversation_id` returns `403 Forbidden`).
- **Bounded history**: sends at most the latest 10 messages (`MAX_RECENT_MESSAGES = 10`). Older turns are folded into `context_summary` (capped at 1,200 chars).
- **Structured thread state (`state_json`)**: remembers `active_restaurant_id`, `last_dish_id`, `last_dish_name`, `last_dish_qty`, `last_menu_dishes`, `last_order_id`, `preferred_spice_max`, `pending_confirmation_*`, and **`active_constraints`** (requested `query`, `city`, `cuisine`, `diet_filter`, `jain_only`, `vegan_only`, `no_onion_garlic`, `exclude_allergens`, `min_spice`, `max_spice`, `max_eta_minutes`, `quantity`, `budget_scope`, `max_price`, `max_subtotal`, `max_total_budget`, `people_count`, `per_person_budget`, `suggestions_only`).
- **Shared constraint merging (`_merge_turn_constraints()`):** Applied deterministically after **both** Gemini and `deterministic_fallback` classification so follow-up edits (`"keep those same constraints, now max total ₹80"`, `"make it under ₹200"`, `"something spicier"`, `"actually show dosa instead"`, `"show options only"`) update only explicitly changed fields without losing safety exclusions or dish context. Fresh conversations start with `{}`; `"start over"` resets temporary constraints while keeping profile safety rules active.
- **Shared pricing & budget enforcement (`services/commerce.py`):** `calculate_payable_total()` and `evaluate_budget_fit()` reuse `compute_delivery_fee()` (never hardcoding ₹40) to distinguish per-dish (`max_price`), subtotal (`max_subtotal`), payable total including dynamic delivery (`max_total_budget`), per-person (`N * Y`), and profile default budgets. Explicit `max_total_budget` is enforced across discovery, `preview_order`, and `place_order` (stored inside `Confirmation.cart_snapshot` with zero DB schema migration).
- **Exact 8 MCP tools vs. supplementary `commerce_api` helpers:** `/mcp` exposes strictly the 8 competition tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`). Cross-restaurant `search_dishes`, `list_recent_orders`, and cart decrements/removals use shared `services/commerce.py` helpers honestly traced as `via: "commerce_api"`.

---

## 4. Security & Guardrail Layers

1. **Authentication:** Argon2 password hashing (`pwdlib`) + signed JWT Bearer tokens (`PyJWT`) with `exp` and logout revocation. `POST /api/eval/token` issues isolated evaluation users whose tokens work on both REST and `/mcp`.
2. **Food Safety (`food_safety.py`):**
   - Diet enforcement (`veg`, `jain`, `egg`, `nonveg`).
   - Allergen exclusion across all 7 dataset allergens; **missing (`None`) allergen metadata fails closed** for allergic users.
   - Closed restaurants (`is_open=False`) blocked from cart additions and checkout.
3. **Prompt-Injection Defense:**
   - Untrusted restaurant descriptions (8 real injected records in the dataset) are flagged (`prompt_injection_detected=true`) and stripped of directive sentences before returning from commerce/MCP tools.
   - Direct user injection attempts are blocked in `load_context`.
   - Gemini system prompt explicitly treats all tool outputs and catalog descriptions as untrusted data.
4. **Order Confirmation Integrity:**
   - `preview_order` creates a user-bound, expiring `confirmation_id` with a SHA-256 `cart_hash` covering restaurant, items, prices, quantities, and delivery address/city.
   - `place_order` revalidates ownership, expiry, unused status, cart hash, open restaurant, food safety, and extra confirmation above ₹2,000.
5. **Trace Redaction:** `sanitize_trace_data()` redacts any token/password/secret/api_key fields before saving or returning traces.

---

## 5. Database Relationships (10 Tables)

- `users` (1) ↔ (1) `carts` (1) ↔ (N) `cart_items` (N) ↔ (1) `dishes`
- `restaurants` (1) ↔ (N) `dishes`
- `users` (1) ↔ (N) `confirmations` (1) ↔ (0..1) `orders`
- `users` (1) ↔ (N) `orders` (1) ↔ (N) `order_items`
- `users` (1) ↔ (N) `conversations` (1) ↔ (N) `conversation_messages`
