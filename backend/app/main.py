"""Twiggy Genie FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.config import settings
from app.database import SessionLocal, get_db, init_db
from app.services.auth import ensure_demo_user
from app.mcp.server import (
    authenticated_mcp_app,
    configure_mcp_db_resolver,
    get_mcp_lifespan_context,
)
from app.routers import auth as auth_router
from app.routers import cart as cart_router
from app.routers import chat as chat_router
from app.routers import eval as eval_router
from app.routers import orders as orders_router
from app.routers import profile as profile_router
from app.routers import restaurants as restaurants_router
from app.routers import voice as voice_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure DB tables & public demo user exist, and manage MCP Streamable HTTP."""
    init_db()
    with SessionLocal() as db:
        ensure_demo_user(db)
    async with get_mcp_lifespan_context():
        yield


app = FastAPI(
    title=settings.app_name,
    description="AI-powered food ordering platform",
    version="1.0.0",
    lifespan=lifespan,
)

# Let the MCP server honor FastAPI dependency overrides (e.g., isolated test DBs).
configure_mcp_db_resolver(lambda: app.dependency_overrides.get(get_db, get_db))

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Phase 3 routers (Auth, Profile, Mandatory Eval Token)
app.include_router(auth_router.router)
app.include_router(profile_router.router)
app.include_router(eval_router.router)

# Phase 4 routers (Restaurants, Dishes, Recommendations, Cart, Orders)
app.include_router(restaurants_router.router)
app.include_router(cart_router.router)
app.include_router(orders_router.router)

# Phase 6 routers (LangGraph AI Agent & Conversation Memory)
app.include_router(chat_router.router)

# Live Voice Conversation authenticated WebSocket router
app.include_router(voice_router.router)

# Phase 5 Remote MCP Server (Streamable HTTP at exact `/mcp` path, no redirect)
app.router.routes.append(
    Route(
        settings.mcp_server_path,
        endpoint=authenticated_mcp_app,
        methods=["GET", "POST", "DELETE", "OPTIONS"],
    )
)


@app.get("/")
def home():
    return {
        "message": "Welcome to Twiggy Genie!",
        "status": "Backend is running",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "Twiggy Genie API",
    }
