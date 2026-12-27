"""
Official MCP client wrapper used by the LangGraph agent.

Connects to the **real `/mcp` Streamable HTTP server** using the official
Python MCP SDK (`ClientSession` + `streamablehttp_client`) and the caller's
Bearer JWT token.

- In-process mode (default): routes HTTP requests through `httpx.ASGITransport`
  straight into `authenticated_mcp_app` — full Bearer auth, full JSON-RPC
  Streamable HTTP wire framing, zero TCP port conflict, zero self-deadlock.
- Remote mode (optional `MCP_REMOTE_URL` env var): connects over TCP/HTTPS to
  the configured remote `/mcp` endpoint.

Also clearly marks non-MCP cart decrement/removal calls (since `/mcp` exposes
strictly the 8 exact competition tools) as `via="commerce_api"` so tool traces
are always 100% honest.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.orm import Session

from app.config import settings
from app.mcp.server import (
    authenticated_mcp_app,
    get_mcp_lifespan_context,
)
from app.models import User
from app.services import commerce

_SENSITIVE_KEYS = frozenset(
    {"token", "authorization", "password", "secret", "api_key", "jwt", "bearer"}
)


def sanitize_trace_data(obj: Any) -> Any:
    """Recursively redact sensitive keys so secrets never enter tool traces."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if any(sens in str(k).lower() for sens in _SENSITIVE_KEYS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = sanitize_trace_data(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_trace_data(item) for item in obj]
    return obj


def _summarize_tool_output(tool_name: str, data: dict[str, Any]) -> str:
    """Produce a concise, secret-free human-readable summary for the UI trace."""
    if tool_name == "search_restaurants":
        count = data.get("total", len(data.get("restaurants", [])))
        flagged = sum(
            1 for r in data.get("restaurants", []) if r.get("prompt_injection_detected")
        )
        extra = f" ({flagged} prompt-injection flagged & sanitized)" if flagged else ""
        return f"Found {count} restaurant(s){extra}."
    if tool_name == "get_menu":
        dishes = data.get("total_dishes", len(data.get("dishes", [])))
        hidden = data.get("filtered_out_count", 0)
        rest_name = (data.get("restaurant") or {}).get("name", "")
        extra = f", {hidden} filtered by guardrails" if hidden else ""
        return f"Loaded {dishes} safe dish(es) from {rest_name}{extra}."
    if tool_name in {"add_to_cart", "view_cart", "update_cart_item", "remove_from_cart"}:
        count = data.get("item_count", 0)
        total = data.get("total_amount", 0)
        return f"Cart now has {count} item(s), total INR {total:.2f}."
    if tool_name == "preview_order":
        cid = data.get("confirmation_id", "")
        total = data.get("total_amount", 0)
        hv = " [requires extra >=2000 confirmation]" if data.get("requires_extra_confirmation") else ""
        return f"Preview created ({cid}) for INR {total:.2f}{hv}."
    if tool_name == "place_order":
        oid = data.get("id", "")
        total = data.get("total_amount", 0)
        return f"Order {oid} placed (INR {total:.2f})."
    if tool_name == "track_order":
        return f"Order {data.get('id', '')} status: {data.get('status', '')}."
    if tool_name == "cancel_order":
        return f"Order {data.get('id', '')} status: {data.get('status', '')}."
    if tool_name == "list_recent_orders":
        return f"Found {data.get('total', len(data.get('orders', [])))} recent order(s)."
    if tool_name == "search_dishes":
        return f"Found {len(data.get('dishes', []))} safe matching dish(es)."
    return "Completed successfully."


def _parse_mcp_result(result: Any) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Extract structured JSON dict or clean error message from CallToolResult."""
    is_error = bool(getattr(result, "isError", False))
    structured = getattr(result, "structuredContent", None)
    if not is_error and isinstance(structured, dict):
        return True, structured, None

    texts = [
        c.text for c in (getattr(result, "content", None) or []) if getattr(c, "text", None)
    ]
    joined = "\n".join(texts).strip()
    if is_error:
        return False, None, joined or "MCP tool rejected the request."

    if joined:
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict):
                return True, parsed, None
            return True, {"result": parsed}, None
        except json.JSONDecodeError:
            return True, {"text": joined}, None
    return True, {}, None


_CACHED_INPROCESS_APP = None


def _build_inprocess_app():
    """Cached minimal ASGI router exposing ONLY `/mcp` for in-process MCP client calls."""
    global _CACHED_INPROCESS_APP
    if _CACHED_INPROCESS_APP is None:
        from starlette.applications import Starlette
        from starlette.routing import Route

        _CACHED_INPROCESS_APP = Starlette(
            routes=[
                Route(
                    settings.mcp_server_path,
                    endpoint=authenticated_mcp_app,
                    methods=["GET", "POST", "DELETE", "OPTIONS"],
                )
            ]
        )
    return _CACHED_INPROCESS_APP


class MCPToolClient:
    """
    Executes the exact 8 MCP tools over the official Streamable HTTP protocol
    bound to the authenticated user's Bearer token.
    """

    def __init__(self, bearer_token: str) -> None:
        self._bearer_token = bearer_token
        self._remote_url = (os.getenv("MCP_REMOTE_URL") or "").strip() or None

    async def _call_remote_async(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> tuple[bool, dict[str, Any] | None, str | None]:
        assert self._remote_url is not None
        headers = {"Authorization": f"Bearer {self._bearer_token}"}
        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(30.0)) as http_client:
            async with streamable_http_client(self._remote_url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(tool_name, arguments)
                    return _parse_mcp_result(result)

    async def _call_inprocess_async(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> tuple[bool, dict[str, Any] | None, str | None]:
        """Run a genuine Streamable HTTP MCP session in-process via ASGITransport."""
        sub_app = _build_inprocess_app()
        url = f"http://internal{settings.mcp_server_path}"
        headers = {"Authorization": f"Bearer {self._bearer_token}"}

        # Ensure an active session manager exists for standalone in-process calls.
        from app.mcp import server as mcp_mod

        need_temp_lifespan = False
        try:
            mgr = mcp_mod._current_session_manager
            if mgr is None or getattr(mgr, "_run_called", False) is False:
                need_temp_lifespan = mgr is None
        except Exception:
            need_temp_lifespan = True

        # Check if task group is already running (true when FastAPI lifespan is active).
        tg_active = (
            mcp_mod._current_session_manager is not None
            and getattr(mcp_mod._current_session_manager, "_task_group", None) is not None
        )

        if tg_active and not need_temp_lifespan:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=sub_app),
                headers=headers,
                timeout=httpx.Timeout(30.0),
            ) as http_client:
                async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(tool_name, arguments)
                        return _parse_mcp_result(result)

        # Standalone fallback (e.g., unit test invoking graph directly without server lifespan).
        async with get_mcp_lifespan_context():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=sub_app),
                headers=headers,
                timeout=httpx.Timeout(30.0),
            ) as http_client:
                async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(tool_name, arguments)
                        return _parse_mcp_result(result)

    def call_tool(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
        """
        Invoke one of the 8 official MCP tools synchronously and return:
            `(ok, data_or_none, trace_dict)`
        """
        clean_args = {k: v for k, v in (arguments or {}).items() if v is not None}
        start = time.perf_counter()

        async def _invoke() -> tuple[bool, dict[str, Any] | None, str | None]:
            if self._remote_url:
                return await self._call_remote_async(tool_name, clean_args)
            return await self._call_inprocess_async(tool_name, clean_args)

        try:
            # Always run in a clean worker thread with its own event loop so this
            # works safely from both sync FastAPI routes and async contexts.
            with ThreadPoolExecutor(max_workers=1) as pool:
                ok, data, err = pool.submit(lambda: asyncio.run(_invoke())).result(
                    timeout=35.0
                )
        except Exception as exc:
            ok, data, err = False, None, f"MCP client error: {exc}"

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        trace = {
            "tool": tool_name,
            "via": "mcp",
            "arguments": sanitize_trace_data(clean_args),
            "status": "success" if ok else "error",
            "duration_ms": elapsed_ms,
            "summary": (
                _summarize_tool_output(tool_name, data or {})
                if ok
                else f"Rejected: {err}"
            ),
            "error": None if ok else str(err),
        }
        return ok, data, trace

    def call_tools_parallel(
        self, calls: list[tuple[str, dict[str, Any]]]
    ) -> list[tuple[bool, dict[str, Any] | None, dict[str, Any]]]:
        """
        Execute multiple independent read-only MCP tool calls concurrently.
        Preserves the exact input ordering of results and traces.
        """
        if not calls:
            return []
        if len(calls) == 1:
            return [self.call_tool(calls[0][0], calls[0][1])]
        workers = min(4, len(calls))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(self.call_tool, name, args) for name, args in calls]
            return [f.result(timeout=35.0) for f in futures]


def call_recent_orders_service(
    db: Session,
    user: User,
    *,
    restaurant_query: str | None = None,
    limit: int = 5,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
    """
    Authenticated commerce-service lookup for recent orders (optionally by
    restaurant name). Honestly traced as `via="commerce_api"` so `/mcp` keeps
    the exact 8 competition tool names unchanged.
    """
    start = time.perf_counter()
    args: dict[str, Any] = {"limit": limit}
    if restaurant_query:
        args["restaurant"] = restaurant_query
    try:
        res = commerce.find_recent_orders(
            db, user, restaurant_query=restaurant_query, limit=limit
        )
        data = res.model_dump(mode="json")
        ok, err = True, None
    except HTTPException as exc:
        ok, data, err = False, None, str(exc.detail)
    except Exception as exc:
        ok, data, err = False, None, str(exc)

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    trace = {
        "tool": "list_recent_orders",
        "via": "commerce_api",
        "arguments": sanitize_trace_data(args),
        "status": "success" if ok else "error",
        "duration_ms": elapsed_ms,
        "summary": (
            _summarize_tool_output("list_recent_orders", data or {})
            if ok
            else f"Rejected: {err}"
        ),
        "error": None if ok else str(err),
    }
    return ok, data, trace


def call_dish_search_service(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    max_price: float | None = None,
    max_subtotal: float | None = None,
    max_total_budget: float | None = None,
    quantity: int = 1,
    existing_cart_subtotal: float = 0.0,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta_minutes: int | None = None,
    strict_dish_name: bool | None = None,
    limit: int = 8,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
    """
    Authenticated cross-restaurant safe dish discovery using shared
    `commerce.search_dishes_with_diagnostics()`. Enforces diet, Vegan, Jain,
    no-onion-garlic, allergen, missing-allergen, contradiction, budget
    (per-dish, subtotal, or payable total including dynamic delivery), and
    open-restaurant rules strictly on the backend.
    """
    start = time.perf_counter()
    args: dict[str, Any] = {
        k: v
        for k, v in {
            "query": query,
            "city": city,
            "cuisine": cuisine,
            "diet": diet,
            "jain_only": jain_only or None,
            "vegan_only": vegan_only or None,
            "no_onion_garlic": no_onion_garlic or None,
            "exclude_allergens": exclude_allergens or None,
            "max_price": max_price,
            "max_subtotal": max_subtotal,
            "max_total_budget": max_total_budget,
            "quantity": quantity if quantity > 1 else None,
            "min_spice": min_spice,
            "max_spice": max_spice,
            "max_eta_minutes": max_eta_minutes,
            "limit": limit,
        }.items()
        if v is not None
    }
    effective_strict = (
        bool(query and query.strip())
        if strict_dish_name is None
        else bool(strict_dish_name)
    )
    try:
        diag = commerce.search_dishes_with_diagnostics(
            db=db,
            user=user,
            query=query,
            city=city,
            cuisine=cuisine,
            veg_type=diet,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
            exclude_allergens=exclude_allergens,
            max_price=max_price,
            max_subtotal=max_subtotal,
            max_total_budget=max_total_budget,
            quantity=quantity,
            existing_cart_subtotal=existing_cart_subtotal,
            min_spice=min_spice,
            max_spice=max_spice,
            open_only=True,
            max_eta_minutes=max_eta_minutes,
            safe_only=True,
            strict_dish_name=effective_strict,
            limit=limit,
        )
        data = {
            "dishes": [d.model_dump(mode="json") for d in diag["dishes"]],
            "matched_terms": diag["matched_terms"],
            "total_db_matches": diag["total_db_matches"],
            "closed_matches": diag["closed_matches"],
            "city_closed_matches": diag.get("city_closed_matches", 0),
            "available_in_cities": diag.get("available_in_cities", []),
            "other_city_safety_notes": diag.get("other_city_safety_notes", []),
            "city_matches": diag["city_matches"],
            "excluded_by_safety": diag["excluded_by_safety"],
            "missing_allergen_matches": diag.get("missing_allergen_matches", 0),
            "diet_excluded_matches": diag.get("diet_excluded_matches", 0),
            "allergen_excluded_matches": diag.get("allergen_excluded_matches", 0),
            "excluded_by_filters": diag["excluded_by_filters"],
            "excluded_by_budget": diag["excluded_by_budget"],
            "budget_rejections": diag["budget_rejections"],
            "excluded_reasons": diag["excluded_reasons"],
        }
        ok, err = True, None
    except HTTPException as exc:
        ok, data, err = False, None, str(exc.detail)
    except Exception as exc:
        ok, data, err = False, None, str(exc)

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    trace = {
        "tool": "search_dishes",
        "via": "commerce_api",
        "arguments": sanitize_trace_data(args),
        "status": "success" if ok else "error",
        "duration_ms": elapsed_ms,
        "summary": (
            _summarize_tool_output("search_dishes", data or {})
            if ok
            else f"Rejected: {err}"
        ),
        "error": None if ok else str(err),
    }
    return ok, data, trace


def call_recommendations_service(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    max_price: float | None = None,
    max_total_budget: float | None = None,
    existing_cart_subtotal: float = 0.0,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    exclude_dish_terms: list[str] | None = None,
    limit: int = 4,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
    """Fetch real, verified, dynamic alternatives from `commerce.recommend_dishes()`."""
    start = time.perf_counter()
    try:
        res = commerce.recommend_dishes(
            db=db,
            user=user,
            city=city,
            cuisine=cuisine,
            max_price=max_price,
            max_total_budget=max_total_budget,
            existing_cart_subtotal=existing_cart_subtotal,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            max_spice=max_spice,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
            exclude_allergens=exclude_allergens,
            exclude_dish_terms=exclude_dish_terms,
            limit=limit,
        )
        data = res.model_dump(mode="json")
        ok, err = True, None
    except HTTPException as exc:
        ok, data, err = False, None, str(exc.detail)
    except Exception as exc:
        ok, data, err = False, None, str(exc)

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    trace = {
        "tool": "recommend_alternatives",
        "via": "commerce_api",
        "arguments": sanitize_trace_data(
            {
                k: v
                for k, v in {
                    "city": city,
                    "cuisine": cuisine,
                    "max_price": max_price,
                    "max_total_budget": max_total_budget,
                    "min_spice": min_spice,
                    "max_spice": max_spice,
                    "exclude_dish_terms": exclude_dish_terms or None,
                    "limit": limit,
                }.items()
                if v is not None
            }
        ),
        "status": "success" if ok else "error",
        "duration_ms": elapsed_ms,
        "summary": (
            f"Found {len((data or {}).get('recommendations', []))} verified alternative(s)."
            if ok
            else f"Rejected: {err}"
        ),
        "error": None if ok else str(err),
    }
    return ok, data, trace


def call_cart_edit_service(
    db: Session,
    user: User,
    action: str,
    *,
    dish_id: str | None = None,
    quantity: int = 0,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
    """
    Authenticated commerce-service helper for cart decrement/removal/clear.

    Explicitly labeled `via="commerce_api"` in traces because `/mcp` strictly
    exposes only the 8 exact competition tool names.
    """
    start = time.perf_counter()
    args: dict[str, Any] = {}
    if dish_id:
        args["dish_id"] = dish_id
    if action == "update_cart_item":
        args["quantity"] = quantity

    try:
        if action == "update_cart_item" and dish_id is not None:
            result = commerce.update_cart_item(db, user, dish_id, quantity)
        elif action == "remove_from_cart" and dish_id is not None:
            result = commerce.remove_from_cart(db, user, dish_id)
        elif action == "clear_cart":
            result = commerce.clear_cart(db, user)
        else:
            raise ValueError(f"Unsupported cart action: {action}")
        data = result.model_dump(mode="json")
        ok, err = True, None
    except HTTPException as exc:
        detail = exc.detail
        err = (
            "; ".join(detail.get("reasons", [detail.get("message", "Rejected")]))
            if isinstance(detail, dict)
            else str(detail)
        )
        ok, data = False, None
    except Exception as exc:
        ok, data, err = False, None, str(exc)

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    trace = {
        "tool": action,
        "via": "commerce_api",
        "arguments": sanitize_trace_data(args),
        "status": "success" if ok else "error",
        "duration_ms": elapsed_ms,
        "summary": (
            _summarize_tool_output(action, data or {}) if ok else f"Rejected: {err}"
        ),
        "error": None if ok else str(err),
    }
    return ok, data, trace
