# Twiggy Genie — Remote MCP Server (`/mcp`)

Twiggy Genie exposes a genuine **Model Context Protocol (MCP)** server built with the official Python MCP SDK (`mcp==1.30.0`) using **Streamable HTTP** transport at:

```text
POST / GET / DELETE  http://127.0.0.1:8000/mcp
```

*(In production, replace `http://127.0.0.1:8000` with your Render backend URL, e.g. `https://<your-service>.onrender.com/mcp`.)*

---

## 1. Authentication

Every request to `/mcp` **must** include a Bearer JWT token obtained from either:
- `POST /api/auth/login` / `POST /api/auth/signup`, or
- `POST /api/eval/token` (mandatory competition evaluation endpoint).

Example request header:

```http
Authorization: Bearer <YOUR_JWT_TOKEN>
```

Security guarantees:
- Missing, malformed, invalid, expired, or logged-out (revoked) tokens are rejected with `401 Unauthorized`.
- Tokens are validated using the shared `get_user_from_bearer_token()` helper.
- **No tool accepts a client-supplied `user_id`**. Every tool operates strictly on the user bound to the verified Bearer token.
- Never share or commit real tokens, `JWT_SECRET_KEY`, or API keys.

### Step 1: Get a test evaluation token (Windows PowerShell)

```powershell
$resp = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$TOKEN = $resp.token
```

---

## 2. The Eight MCP Tools

All eight tools call the shared `app.services.commerce` functions directly, preserving all food-safety guardrails, prompt-injection sanitization, ETA transparency, closed-restaurant blocking, and order confirmation checks.

| Tool Name | Purpose | Parameters |
| --- | --- | --- |
| `search_restaurants` | Search & filter restaurants with ETA and sanitized descriptions | `query?`, `city?`, `cuisine?`, `min_rating?`, `max_price_band?`, `is_open?`, `max_eta_minutes?`, `limit=20`, `offset=0` |
| `get_menu` | Retrieve a restaurant menu filtered by profile & query rules | `restaurant_id` *(req)*, `query?`, `veg_type?`, `jain_only=false`, `exclude_allergens?`, `max_price?`, `max_prep_minutes?`, `min_rating?`, `min_spice?`, `max_spice?`, `safe_only=true` |
| `add_to_cart` | Add a dish after diet, allergen, missing-allergen, and open-restaurant checks | `dish_id` *(req)*, `quantity=1` |
| `view_cart` | View current user's cart, totals, fees, ETA, and warnings | *(none)* |
| `preview_order` | Revalidate cart and issue an expiring `confirmation_id` + SHA-256 `cart_hash` | `delivery_address?`, `delivery_city?` |
| `place_order` | Place order using a valid confirmation ID (requires `extra_confirmation=true` above ₹2,000) | `confirmation_id` *(req)*, `extra_confirmation=false` |
| `track_order` | Track an owned order's status, timestamps, items, and ETA | `order_id` *(req)* |
| `cancel_order` | Cancel an owned order while `PLACED`, `ACCEPTED`, or `PREPARING` | `order_id` *(req)*, `reason?` |

---

## 3. Connecting an External MCP Client

### Example: Python MCP SDK (`streamablehttp_client`)

```python
import asyncio
import os
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    url = "http://127.0.0.1:8000/mcp"
    headers = {"Authorization": f"Bearer {os.environ['TWIGGY_BEARER_TOKEN']}"}

    async with streamablehttp_client(url, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print([t.name for t in tools.tools])

            result = await session.call_tool(
                "search_restaurants",
                {"city": "Bengaluru", "is_open": True, "limit": 5},
            )
            print(result.structuredContent)

asyncio.run(main())
```

### Example: Generic JSON Config for MCP-Compatible Assistants

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "transport": "streamable-http",
      "headers": {
        "Authorization": "Bearer ${TWIGGY_BEARER_TOKEN}"
      }
    }
  }
}
```

---

## 4. Safety & Order Confirmation Rules

- **Allergen safety:** Missing (`None`) allergen metadata fails closed for users with declared allergens.
- **Prompt-injection defence:** Restaurant descriptions are untrusted data; instruction-like text is flagged (`prompt_injection_detected: true`) and stripped from display output.
- **Confirmation integrity:** `place_order` rejects missing, invalid, expired, reused, cross-user, or stale (cart changed since preview) confirmation IDs.
- **High-value protection:** Orders strictly exceeding **₹2,000** require `extra_confirmation=true`.
