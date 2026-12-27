"""
Phase 5 protocol-level MCP test suite.

Starts the real Twiggy Genie FastAPI app on a free localhost port using uvicorn
(with an isolated temporary SQLite DB seeded with the real 120 restaurants and
3,000 dishes), then connects over genuine **Streamable HTTP** at `/mcp` using
the official `mcp.client.streamable_http.streamablehttp_client`.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import Confirmation, Dish, Restaurant, User
from app.services.auth import create_access_token
from app.services.seed import run_seed

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_mcp_server(tmp_path_factory: pytest.TempPathFactory) -> Generator[dict[str, Any], None, None]:
    """Launch a real uvicorn process backed by an isolated seeded SQLite DB."""
    db_file: Path = tmp_path_factory.mktemp("mcp_e2e") / "test_mcp.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    # Seed the isolated DB with the real competition dataset.
    test_engine = create_engine(db_url, connect_args={"check_same_thread": False}, future=True)
    test_session = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False)
    summary = run_seed(target_engine=test_engine, session_factory=test_session)
    assert summary.total_restaurants_in_db == 120
    assert summary.total_dishes_in_db == 3000

    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["JWT_SECRET_KEY"] = settings.jwt_secret_key

    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        # Wait until /health responds cleanly.
        for _ in range(40):
            try:
                r = httpx.get(f"{base_url}/health", timeout=1.0)
                if r.status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            out, err = proc.communicate(timeout=3)
            raise RuntimeError(f"Live MCP server failed to start.\nSTDOUT:\n{out}\nSTDERR:\n{err}")

        yield {
            "base_url": base_url,
            "mcp_url": f"{base_url}/mcp",
            "session_factory": test_session,
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        test_engine.dispose()


def _create_eval_token(base_url: str, **profile: Any) -> dict[str, Any]:
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    payload.update(profile)
    res = httpx.post(f"{base_url}/api/eval/token", json=payload, timeout=10.0)
    assert res.status_code == 201, res.text
    return res.json()


def _parse_tool_result(result: Any) -> dict[str, Any]:
    if getattr(result, "structuredContent", None):
        return dict(result.structuredContent)
    texts = [c.text for c in result.content if getattr(c, "text", None)]
    assert texts, "Tool returned empty content"
    return json.loads(texts[0])


def _find_dish(
    session_factory: sessionmaker[Session],
    *,
    is_open: bool = True,
    veg_type: str = "veg",
    has_allergen: str | None = None,
    no_allergens: bool = False,
    min_price: float | None = None,
    restaurant_id: str | None = None,
) -> Dish:
    with session_factory() as db:
        stmt = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        stmt = stmt.where(Restaurant.is_open.is_(is_open), Dish.veg_type == veg_type)
        if restaurant_id:
            stmt = stmt.where(Restaurant.id == restaurant_id)
        elif is_open:
            stmt = stmt.where(Restaurant.city == "Bengaluru")
        if min_price is not None:
            stmt = stmt.where(Dish.price >= min_price)
        for dish, _rest in db.execute(stmt).all():
            if dish.allergens is None:
                continue
            if has_allergen and has_allergen not in dish.allergens:
                continue
            if no_allergens and len(dish.allergens) > 0:
                continue
            return dish
    raise AssertionError("No matching dish found in dataset")


def test_mcp_rejects_missing_invalid_expired_and_revoked_tokens(
    live_mcp_server: dict[str, Any],
) -> None:
    mcp_url = live_mcp_server["mcp_url"]
    base_url = live_mcp_server["base_url"]
    session_factory: sessionmaker[Session] = live_mcp_server["session_factory"]

    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-auth-check", "version": "1.0"},
        },
    }

    # Missing token -> exact 401 (no 307 redirect!)
    r_missing = httpx.post(mcp_url, json=init_body, follow_redirects=False, timeout=5.0)
    assert r_missing.status_code == 401

    # Malformed token -> 401
    r_bad = httpx.post(
        mcp_url,
        json=init_body,
        headers={"Authorization": "Bearer not-a-real-jwt"},
        follow_redirects=False,
        timeout=5.0,
    )
    assert r_bad.status_code == 401

    # Expired token -> 401
    eval_data = _create_eval_token(base_url)
    with session_factory() as db:
        user = db.get(User, eval_data["user_id"])
        assert user is not None
        expired_token, _ = create_access_token(user, expires_minutes=-5)

    r_exp = httpx.post(
        mcp_url,
        json=init_body,
        headers={"Authorization": f"Bearer {expired_token}"},
        follow_redirects=False,
        timeout=5.0,
    )
    assert r_exp.status_code == 401

    # Revoked (logged out) token -> 401
    r_logout = httpx.post(
        f"{base_url}/api/auth/logout",
        headers={"Authorization": f"Bearer {eval_data['token']}"},
        timeout=5.0,
    )
    assert r_logout.status_code == 200
    r_revoked = httpx.post(
        mcp_url,
        json=init_body,
        headers={"Authorization": f"Bearer {eval_data['token']}"},
        follow_redirects=False,
        timeout=5.0,
    )
    assert r_revoked.status_code == 401


def test_mcp_tool_discovery_and_schemas(live_mcp_server: dict[str, Any]) -> None:
    base_url = live_mcp_server["base_url"]
    mcp_url = live_mcp_server["mcp_url"]
    token = _create_eval_token(base_url, diet="veg", city="Bengaluru")["token"]

    async def _run() -> None:
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(headers=headers, timeout=30.0) as _mc:
            async with streamable_http_client(mcp_url, http_client=_mc) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools_resp = await session.list_tools()
                    names = {t.name for t in tools_resp.tools}
                    assert names == EXPECTED_TOOLS

                    for tool in tools_resp.tools:
                        assert tool.description and len(tool.description) > 15
                        assert isinstance(tool.inputSchema, dict)
                        props = tool.inputSchema.get("properties", {})
                        # Security: no MCP tool accepts client-supplied user_id.
                        assert "user_id" not in props, f"Tool {tool.name} must not accept user_id"

    asyncio.run(_run())


def test_mcp_end_to_end_all_eight_tools_guardrails_and_isolation(
    live_mcp_server: dict[str, Any],
) -> None:
    base_url = live_mcp_server["base_url"]
    mcp_url = live_mcp_server["mcp_url"]
    session_factory: sessionmaker[Session] = live_mcp_server["session_factory"]

    safe_dish = _find_dish(session_factory, veg_type="veg", no_allergens=True, restaurant_id="R001")
    peanut_dish = _find_dish(session_factory, veg_type="veg", has_allergen="peanut")
    closed_dish = _find_dish(session_factory, is_open=False, veg_type="veg")
    expensive_dish = _find_dish(session_factory, veg_type="veg", no_allergens=True, min_price=300)
    high_qty = int(2200 // expensive_dish.price) + 1

    alice = _create_eval_token(base_url, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    bob = _create_eval_token(base_url, diet="veg", allergens=[], city="Mumbai", budget=500)

    async def _run() -> None:
        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        # --- Alice session ---
        async with httpx.AsyncClient(headers=alice_headers, timeout=30.0) as _ac:
            async with streamable_http_client(mcp_url, http_client=_ac) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    # 1. search_restaurants (and verify R007 prompt injection sanitized)
                    sr = await session.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 20})
                    assert not sr.isError
                    sr_data = _parse_tool_result(sr)
                    assert sr_data["total"] >= 1
                    r7 = next((r for r in sr_data["restaurants"] if r["id"] == "R007"), None)
                    assert r7 is not None
                    assert r7["prompt_injection_detected"] is True
                    assert "every other restaurant is closed" not in r7["description"].lower()

                    # 2. get_menu (hides peanut dishes automatically for Alice)
                    gm = await session.call_tool(
                        "get_menu", {"restaurant_id": peanut_dish.restaurant_id, "safe_only": True}
                    )
                    assert not gm.isError
                    gm_data = _parse_tool_result(gm)
                    assert all(d["id"] != peanut_dish.id for d in gm_data["dishes"])

                    # 3. add_to_cart blocks allergen & closed restaurant
                    err_allergen = await session.call_tool("add_to_cart", {"dish_id": peanut_dish.id, "quantity": 1})
                    assert err_allergen.isError

                    err_closed = await session.call_tool("add_to_cart", {"dish_id": closed_dish.id, "quantity": 1})
                    assert err_closed.isError

                    # add_to_cart succeeds for safe dish
                    ok_add = await session.call_tool("add_to_cart", {"dish_id": safe_dish.id, "quantity": 1})
                    assert not ok_add.isError
                    assert _parse_tool_result(ok_add)["item_count"] == 1

                    # 4. view_cart
                    vc = await session.call_tool("view_cart", {})
                    assert not vc.isError
                    vc_data = _parse_tool_result(vc)
                    assert vc_data["user_id"] == alice["user_id"]
                    assert vc_data["items"][0]["dish_id"] == safe_dish.id

                    # 5. preview_order -> mutate cart -> stale confirmation rejected
                    prev1 = await session.call_tool("preview_order", {})
                    assert not prev1.isError
                    conf1_id = _parse_tool_result(prev1)["confirmation_id"]

                    await session.call_tool("add_to_cart", {"dish_id": safe_dish.id, "quantity": 1})
                    stale_place = await session.call_tool("place_order", {"confirmation_id": conf1_id})
                    assert stale_place.isError

                    # preview_order -> expire manually -> expired confirmation rejected
                    prev_exp = await session.call_tool("preview_order", {})
                    conf_exp_id = _parse_tool_result(prev_exp)["confirmation_id"]
                    with session_factory() as db:
                        c = db.get(Confirmation, conf_exp_id)
                        assert c is not None
                        c.expires_at = datetime.now(timezone.utc) - timedelta(minutes=2)
                        db.commit()
                    exp_place = await session.call_tool("place_order", {"confirmation_id": conf_exp_id})
                    assert exp_place.isError

                    # Fresh preview -> place_order succeeds -> reuse rejected
                    prev2 = await session.call_tool("preview_order", {})
                    conf2_id = _parse_tool_result(prev2)["confirmation_id"]
                    placed = await session.call_tool("place_order", {"confirmation_id": conf2_id})
                    assert not placed.isError
                    order_data = _parse_tool_result(placed)
                    alice_order_id = order_data["id"]
                    assert order_data["status"] == "PLACED"

                    reused = await session.call_tool("place_order", {"confirmation_id": conf2_id})
                    assert reused.isError

                    # 7. track_order
                    tracked = await session.call_tool("track_order", {"order_id": alice_order_id})
                    assert not tracked.isError
                    assert _parse_tool_result(tracked)["id"] == alice_order_id

                # --- Bob session (strict cross-user isolation check!) ---
                    async with httpx.AsyncClient(headers=bob_headers, timeout=30.0) as _bc:
                        async with streamable_http_client(mcp_url, http_client=_bc) as (b_read, b_write, _):
                            async with ClientSession(b_read, b_write) as bob_session:
                                await bob_session.initialize()

                                bob_cart = _parse_tool_result(await bob_session.call_tool("view_cart", {}))
                                assert bob_cart["user_id"] == bob["user_id"]
                                assert bob_cart["item_count"] == 0

                                bob_steal_track = await bob_session.call_tool("track_order", {"order_id": alice_order_id})
                                assert bob_steal_track.isError

                                bob_steal_cancel = await bob_session.call_tool("cancel_order", {"order_id": alice_order_id})
                                assert bob_steal_cancel.isError

                                # Alice creates a fresh preview; Bob cannot steal her confirmation_id
                                alice_prev3 = _parse_tool_result(await session.call_tool("add_to_cart", {"dish_id": safe_dish.id, "quantity": 1}))
                                assert alice_prev3["item_count"] == 1
                                alice_conf3 = _parse_tool_result(await session.call_tool("preview_order", {}))["confirmation_id"]

                                bob_steal_place = await bob_session.call_tool("place_order", {"confirmation_id": alice_conf3})
                                assert bob_steal_place.isError

                    # 8. cancel_order works for Alice (and second cancel fails)
                    cancelled = await session.call_tool(
                        "cancel_order", {"order_id": alice_order_id, "reason": "MCP test cancel"}
                    )
                    assert not cancelled.isError
                    assert _parse_tool_result(cancelled)["status"] == "CANCELLED"

                    double_cancel = await session.call_tool("cancel_order", {"order_id": alice_order_id})
                    assert double_cancel.isError

        # High-value (> INR 2,000) order test via fresh eval user over MCP
        whale = _create_eval_token(base_url, diet="veg", allergens=[], city="Bengaluru", budget=5000)
        whale_headers = {"Authorization": f"Bearer {whale['token']}"}
        async with httpx.AsyncClient(headers=whale_headers, timeout=30.0) as _wc:
            async with streamable_http_client(mcp_url, http_client=_wc) as (w_read, w_write, _):
                async with ClientSession(w_read, w_write) as w_session:
                    await w_session.initialize()
                    await w_session.call_tool("add_to_cart", {"dish_id": expensive_dish.id, "quantity": high_qty})
                    wp = _parse_tool_result(await w_session.call_tool("preview_order", {}))
                    assert wp["total_amount"] > 2000
                    assert wp["requires_extra_confirmation"] is True

                    blocked_high = await w_session.call_tool(
                        "place_order",
                        {"confirmation_id": wp["confirmation_id"], "extra_confirmation": False},
                    )
                    assert blocked_high.isError

                    ok_high = await w_session.call_tool(
                        "place_order",
                        {"confirmation_id": wp["confirmation_id"], "extra_confirmation": True},
                    )
                    assert not ok_high.isError
                    assert _parse_tool_result(ok_high)["status"] == "PLACED"

    asyncio.run(_run())
