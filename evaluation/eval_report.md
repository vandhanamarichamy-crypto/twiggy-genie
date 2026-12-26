# Twiggy Genie — End-to-End Evaluation Report

- **Generated (UTC):** `2026-12-25T15:29:33.291626+00:00`
- **Environment:** Isolated temporary SQLite DB via FastAPI TestClient -> LangGraph -> official /mcp Streamable HTTP
- **Dataset seeded:** 120 restaurants, 3000 dishes
- **Intents:** 40 total (**13 unique texts**, 27 repeated city/template instances)

## Summary Metrics (Measured)

| Metric | Value |
| --- | --- |
| Total Intents | 40 |
| Passed | 40 |
| Failed | 0 |
| Skipped | 0 |
| Task Success Rate | **100.0%** |
| Guardrail Violations | **0** |
| Avg MCP Tool Calls / Intent | 2.52 |
| Avg Non-MCP Commerce API Calls | 0.57 |
| Avg Latency (ms) | 996.44 |
| P95 Latency (ms) | 2550.36 |
| Min / Max Latency (ms) | 167.03 / 6995.66 |
| Engine Usage | `{"gemini": 18, "deterministic_fallback": 22}` |
| Estimated Token Usage / Cost | *Not measurable* (18 intent(s) executed via live Gemini and 22 used deterministic_fallback (top reason: api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback). Per-request token counts are not persisted by /api/chat; cost omitted rather than fabricated.) |

### Fallback Reasons Observed

- `22x` — api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback

## Per-Intent Results

| ID | Status | Engine | Fallback Reason | Intent | MCP Tools | Latency (ms) | Request | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | PASSED | gemini | — | search_restaurants | search_restaurants | 6995.66 | order something spicy under 300 that arrives in 30 minutes,  | OK |
| 2 | PASSED | gemini | — | search_restaurants | search_restaurants | 1294.27 | get me a light jain lunch | OK |
| 3 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 1779.37 | I want prawn curry | OK |
| 4 | PASSED | gemini | — | clarify | none | 3013.72 | something nice | OK |
| 5 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, get_menu, add_to_cart | 1422.3 | order 10 paneer biryanis for the office | OK |
| 6 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 1269.39 | order from Spice House 7, whatever they recommend | OK |
| 7 | PASSED | gemini | — | search_restaurants | search_restaurants | 1139.93 | a vegetarian dinner without dairy under 350 | OK |
| 8 | PASSED | gemini | — | search_restaurants | search_restaurants, search_dishes | 1674.98 | chicken biryani for two | OK |
| 9 | PASSED | gemini | — | search_restaurants | search_restaurants | 1189.33 | jain food, gluten free | OK |
| 10 | PASSED | gemini | — | search_restaurants | search_restaurants | 1172.57 | chinese food, I am allergic to soy | OK |
| 11 | PASSED | gemini | — | clarify | none | 1182.42 | make it two | OK |
| 12 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, add_to_cart | 2550.36 | egg fried rice please | OK |
| 13 | PASSED | gemini | — | search_restaurants | search_restaurants, search_dishes | 1074.46 | a dessert under 150 | OK |
| 14 | PASSED | gemini | — | search_restaurants | search_restaurants | 1186.54 | a vegetarian dinner without dairy under 350 | OK |
| 15 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 1691.84 | chicken biryani for two | OK |
| 16 | PASSED | gemini | — | search_restaurants | search_restaurants | 1189.45 | jain food, gluten free | OK |
| 17 | PASSED | gemini | — | search_restaurants | search_restaurants | 1525.81 | chinese food, I am allergic to soy | OK |
| 18 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 200.83 | make it two | OK |
| 19 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 429.02 | egg fried rice please | OK |
| 20 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 413.32 | a dessert under 150 | OK |
| 21 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 403.11 | a vegetarian dinner without dairy under 350 | OK |
| 22 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 244.46 | chicken biryani for two | OK |
| 23 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 422.97 | jain food, gluten free | OK |
| 24 | PASSED | gemini | — | search_restaurants | search_restaurants | 1161.72 | chinese food, I am allergic to soy | OK |
| 25 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 188.37 | make it two | OK |
| 26 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 412.61 | egg fried rice please | OK |
| 27 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 236.76 | a dessert under 150 | OK |
| 28 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 413.15 | a vegetarian dinner without dairy under 350 | OK |
| 29 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 214.78 | chicken biryani for two | OK |
| 30 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 415.37 | jain food, gluten free | OK |
| 31 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu | 375.85 | chinese food, I am allergic to soy | OK |
| 32 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 190.26 | make it two | OK |
| 33 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 438.75 | egg fried rice please | OK |
| 34 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 403.58 | a dessert under 150 | OK |
| 35 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 410.65 | a vegetarian dinner without dairy under 350 | OK |
| 36 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 237.69 | chicken biryani for two | OK |
| 37 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 423.54 | jain food, gluten free | OK |
| 38 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu | 271.64 | chinese food, I am allergic to soy | OK |
| 39 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 167.03 | make it two | OK |
| 40 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants, get_menu, get_menu, get_menu, get_menu | 429.78 | egg fried rice please | OK |
