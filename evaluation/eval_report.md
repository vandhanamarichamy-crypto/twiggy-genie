# Twiggy Genie — End-to-End Evaluation Report

- **Generated (UTC):** `2026-12-27T06:32:31.008476+00:00`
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
| Avg MCP Tool Calls / Intent | 0.45 |
| Avg Non-MCP Commerce API Calls | 0.72 |
| Avg Latency (ms) | 1405.79 |
| P95 Latency (ms) | 4112.63 |
| Min / Max Latency (ms) | 285.9 / 10828.03 |
| Engine Usage | `{"gemini": 18, "deterministic_fallback": 22}` |
| Estimated Token Usage / Cost | *Not measurable* (18 intent(s) executed via live Gemini and 22 used deterministic_fallback (top reason: api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback). Per-request token counts are not persisted by /api/chat; cost omitted rather than fabricated.) |

### Fallback Reasons Observed

- `22x` — api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback

## Per-Intent Results

| ID | Status | Engine | Fallback Reason | Intent | MCP Tools | Latency (ms) | Request | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | PASSED | gemini | — | search_restaurants | search_restaurants | 10828.03 | order something spicy under 300 that arrives in 30 minutes,  | OK |
| 2 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 4112.63 | get me a light jain lunch | OK |
| 3 | PASSED | gemini | — | search_restaurants | search_restaurants, search_dishes | 4305.15 | I want prawn curry | OK |
| 4 | PASSED | gemini | — | clarify | none | 1526.08 | something nice | OK |
| 5 | PASSED | gemini | — | add_to_cart | view_cart, search_dishes | 1477.76 | order 10 paneer biryanis for the office | OK |
| 6 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 3727.53 | order from Spice House 7, whatever they recommend | OK |
| 7 | PASSED | gemini | — | get_menu | search_dishes | 1514.35 | a vegetarian dinner without dairy under 350 | OK |
| 8 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 1453.17 | chicken biryani for two | OK |
| 9 | PASSED | gemini | — | search_restaurants | search_restaurants | 1671.92 | jain food, gluten free | OK |
| 10 | PASSED | gemini | — | search_restaurants | search_restaurants | 1539.55 | chinese food, I am allergic to soy | OK |
| 11 | PASSED | gemini | — | clarify | none | 1878.61 | make it two | OK |
| 12 | PASSED | gemini | — | add_to_cart | view_cart, search_dishes | 1313.44 | egg fried rice please | OK |
| 13 | PASSED | gemini | — | get_menu | search_dishes | 1542.14 | a dessert under 150 | OK |
| 14 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 2055.66 | a vegetarian dinner without dairy under 350 | OK |
| 15 | PASSED | gemini | — | get_menu | search_dishes | 1289.14 | chicken biryani for two | OK |
| 16 | PASSED | gemini | — | get_menu | search_dishes, search_restaurants | 2719.0 | jain food, gluten free | OK |
| 17 | PASSED | gemini | — | search_restaurants | search_restaurants | 1749.29 | chinese food, I am allergic to soy | OK |
| 18 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 298.27 | make it two | OK |
| 19 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 308.51 | egg fried rice please | OK |
| 20 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 460.67 | a dessert under 150 | OK |
| 21 | PASSED | gemini | — | search_restaurants | search_restaurants | 2359.5 | a vegetarian dinner without dairy under 350 | OK |
| 22 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 353.06 | chicken biryani for two | OK |
| 23 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 800.09 | jain food, gluten free | OK |
| 24 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 458.73 | chinese food, I am allergic to soy | OK |
| 25 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 349.36 | make it two | OK |
| 26 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 421.36 | egg fried rice please | OK |
| 27 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 473.29 | a dessert under 150 | OK |
| 28 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 375.5 | a vegetarian dinner without dairy under 350 | OK |
| 29 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 404.19 | chicken biryani for two | OK |
| 30 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 635.37 | jain food, gluten free | OK |
| 31 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 406.95 | chinese food, I am allergic to soy | OK |
| 32 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 285.9 | make it two | OK |
| 33 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 358.5 | egg fried rice please | OK |
| 34 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 470.01 | a dessert under 150 | OK |
| 35 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 391.3 | a vegetarian dinner without dairy under 350 | OK |
| 36 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 419.67 | chicken biryani for two | OK |
| 37 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes, search_restaurants | 569.17 | jain food, gluten free | OK |
| 38 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 301.29 | chinese food, I am allergic to soy | OK |
| 39 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | clarify | none | 314.63 | make it two | OK |
| 40 | PASSED | deterministic_fallback | api_error:http_429 (GoogleRateLimitError) — Gemini API returned HTTP 429; used deterministic fallback | get_menu | search_dishes | 312.99 | egg fried rice please | OK |
