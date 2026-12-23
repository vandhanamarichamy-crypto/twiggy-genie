# Twiggy Genie — End-to-End Evaluation Report

- **Generated (UTC):** `2026-12-23T03:46:54.113356+00:00`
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
| Avg MCP Tool Calls / Intent | 3.3 |
| Avg Non-MCP Commerce API Calls | 0 |
| Avg Latency (ms) | 1627.44 |
| P95 Latency (ms) | 1916.13 |
| Min / Max Latency (ms) | 1050.94 / 8450.08 |
| Engine Usage | `{"deterministic_fallback": 40}` |
| Estimated Token Usage / Cost | *Not measurable* (Not measurable while deterministic_fallback is active; Gemini API returned 403 CONSUMER_SUSPENDED for configured project.) |

### Fallback Reasons Observed

- `40x` — Gemini API unavailable (GooglePermissionDeniedError); used deterministic fallback

## Per-Intent Results

| ID | Status | Engine | Intent | MCP Tools | Latency (ms) | Request | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 8450.08 | order something spicy under 300 that arrives in 30 minutes,  | OK |
| 2 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1426.68 | get me a light jain lunch | OK |
| 3 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1852.58 | I want prawn curry | OK |
| 4 | PASSED | deterministic_fallback | clarify | none | 1050.94 | something nice | OK |
| 5 | PASSED | deterministic_fallback | get_menu | search_restaurants | 1170.97 | order 10 paneer biryanis for the office | OK |
| 6 | PASSED | deterministic_fallback | search_restaurants | search_restaurants | 1668.17 | order from Spice House 7, whatever they recommend | OK |
| 7 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1439.44 | a vegetarian dinner without dairy under 350 | OK |
| 8 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu | 1260.92 | chicken biryani for two | OK |
| 9 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1402.92 | jain food, gluten free | OK |
| 10 | PASSED | deterministic_fallback | get_menu | search_restaurants | 1513.13 | chinese food, I am allergic to soy | OK |
| 11 | PASSED | deterministic_fallback | clarify | none | 1175.07 | make it two | OK |
| 12 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1718.13 | egg fried rice please | OK |
| 13 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1373.84 | a dessert under 150 | OK |
| 14 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1535.11 | a vegetarian dinner without dairy under 350 | OK |
| 15 | PASSED | deterministic_fallback | get_menu | search_restaurants | 1065.68 | chicken biryani for two | OK |
| 16 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1419.19 | jain food, gluten free | OK |
| 17 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1561.96 | chinese food, I am allergic to soy | OK |
| 18 | PASSED | deterministic_fallback | clarify | none | 1129.16 | make it two | OK |
| 19 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu | 1470.67 | egg fried rice please | OK |
| 20 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 2629.51 | a dessert under 150 | OK |
| 21 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1369.01 | a vegetarian dinner without dairy under 350 | OK |
| 22 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu | 1154.66 | chicken biryani for two | OK |
| 23 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1916.13 | jain food, gluten free | OK |
| 24 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu | 1247.63 | chinese food, I am allergic to soy | OK |
| 25 | PASSED | deterministic_fallback | clarify | none | 1058.89 | make it two | OK |
| 26 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu | 1311.95 | egg fried rice please | OK |
| 27 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1354.48 | a dessert under 150 | OK |
| 28 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1287.46 | a vegetarian dinner without dairy under 350 | OK |
| 29 | PASSED | deterministic_fallback | get_menu | search_restaurants | 1133.76 | chicken biryani for two | OK |
| 30 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1824.83 | jain food, gluten free | OK |
| 31 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu | 1867.99 | chinese food, I am allergic to soy | OK |
| 32 | PASSED | deterministic_fallback | clarify | none | 1100.38 | make it two | OK |
| 33 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1551.31 | egg fried rice please | OK |
| 34 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1742.1 | a dessert under 150 | OK |
| 35 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1796.61 | a vegetarian dinner without dairy under 350 | OK |
| 36 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu | 1201.5 | chicken biryani for two | OK |
| 37 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1550.93 | jain food, gluten free | OK |
| 38 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu | 1847.83 | chinese food, I am allergic to soy | OK |
| 39 | PASSED | deterministic_fallback | clarify | none | 1094.22 | make it two | OK |
| 40 | PASSED | deterministic_fallback | get_menu | search_restaurants, get_menu, get_menu, get_menu, get_menu | 1371.86 | egg fried rice please | OK |
