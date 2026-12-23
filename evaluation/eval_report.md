# Twiggy Genie — End-to-End Evaluation Report

- **Generated (UTC):** `2026-12-23T15:45:12.719604+00:00`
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
| Avg MCP Tool Calls / Intent | 1.98 |
| Avg Non-MCP Commerce API Calls | 0 |
| Avg Latency (ms) | 4035.5 |
| P95 Latency (ms) | 9351.59 |
| Min / Max Latency (ms) | 957.61 / 14287.35 |
| Engine Usage | `{"gemini": 32, "deterministic_fallback": 8}` |
| Estimated Token Usage / Cost | *Not measurable* (32 intent(s) executed via live Gemini and 8 used deterministic_fallback (top reason: api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback). Per-request token counts are not persisted by /api/chat; cost omitted rather than fabricated.) |

### Fallback Reasons Observed

- `8x` — api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback

## Per-Intent Results

| ID | Status | Engine | Fallback Reason | Intent | MCP Tools | Latency (ms) | Request | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | PASSED | gemini | — | search_restaurants | search_restaurants | 6961.29 | order something spicy under 300 that arrives in 30 minutes,  | OK |
| 2 | PASSED | gemini | — | search_restaurants | search_restaurants | 6977.93 | get me a light jain lunch | OK |
| 3 | PASSED | gemini | — | search_restaurants | search_restaurants | 1184.51 | I want prawn curry | OK |
| 4 | PASSED | gemini | — | clarify | none | 2426.95 | something nice | OK |
| 5 | PASSED | gemini | — | preview_order | preview_order | 1920.67 | order 10 paneer biryanis for the office | OK |
| 6 | PASSED | gemini | — | search_restaurants | search_restaurants | 1206.38 | order from Spice House 7, whatever they recommend | OK |
| 7 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1080.78 | a vegetarian dinner without dairy under 350 | OK |
| 8 | PASSED | gemini | — | search_restaurants | search_restaurants | 1172.1 | chicken biryani for two | OK |
| 9 | PASSED | gemini | — | search_restaurants | search_restaurants | 4701.48 | jain food, gluten free | OK |
| 10 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants | 957.61 | chinese food, I am allergic to soy | OK |
| 11 | PASSED | gemini | — | clarify | none | 6501.65 | make it two | OK |
| 12 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, add_to_cart | 1459.94 | egg fried rice please | OK |
| 13 | PASSED | gemini | — | search_restaurants | search_restaurants | 5707.67 | a dessert under 150 | OK |
| 14 | PASSED | gemini | — | search_restaurants | search_restaurants | 4596.1 | a vegetarian dinner without dairy under 350 | OK |
| 15 | PASSED | gemini | — | search_restaurants | search_restaurants | 5307.99 | chicken biryani for two | OK |
| 16 | PASSED | gemini | — | search_restaurants | search_restaurants | 2025.49 | jain food, gluten free | OK |
| 17 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 3702.14 | chinese food, I am allergic to soy | OK |
| 18 | PASSED | gemini | — | clarify | none | 5495.65 | make it two | OK |
| 19 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, add_to_cart | 9351.59 | egg fried rice please | OK |
| 20 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 2580.15 | a dessert under 150 | OK |
| 21 | PASSED | gemini | — | search_restaurants | search_restaurants | 4811.88 | a vegetarian dinner without dairy under 350 | OK |
| 22 | PASSED | gemini | — | search_restaurants | search_restaurants | 1811.55 | chicken biryani for two | OK |
| 23 | PASSED | gemini | — | search_restaurants | search_restaurants | 1605.47 | jain food, gluten free | OK |
| 24 | PASSED | gemini | — | search_restaurants | search_restaurants | 12422.1 | chinese food, I am allergic to soy | OK |
| 25 | PASSED | gemini | — | clarify | none | 3598.21 | make it two | OK |
| 26 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, get_menu, add_to_cart | 7205.05 | egg fried rice please | OK |
| 27 | PASSED | gemini | — | search_restaurants | search_restaurants | 1665.72 | a dessert under 150 | OK |
| 28 | PASSED | gemini | — | search_restaurants | search_restaurants | 14287.35 | a vegetarian dinner without dairy under 350 | OK |
| 29 | PASSED | gemini | — | search_restaurants | search_restaurants | 8005.19 | chicken biryani for two | OK |
| 30 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 3799.81 | jain food, gluten free | OK |
| 31 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu | 1922.54 | chinese food, I am allergic to soy | OK |
| 32 | PASSED | gemini | — | clarify | none | 2709.1 | make it two | OK |
| 33 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, add_to_cart | 1471.74 | egg fried rice please | OK |
| 34 | PASSED | gemini | — | search_restaurants | search_restaurants | 1530.7 | a dessert under 150 | OK |
| 35 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 5807.65 | a vegetarian dinner without dairy under 350 | OK |
| 36 | PASSED | gemini | — | search_restaurants | search_restaurants | 1189.21 | chicken biryani for two | OK |
| 37 | PASSED | deterministic_fallback | api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503; used deterministic fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1158.47 | jain food, gluten free | OK |
| 38 | PASSED | gemini | — | search_restaurants | search_restaurants | 1018.4 | chinese food, I am allergic to soy | OK |
| 39 | PASSED | gemini | — | clarify | none | 6183.78 | make it two | OK |
| 40 | PASSED | gemini | — | add_to_cart | view_cart, search_restaurants, get_menu, get_menu, get_menu, add_to_cart | 3898.01 | egg fried rice please | OK |
