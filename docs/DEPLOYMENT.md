# Twiggy Genie — Production Deployment Guide

Architecture: **Neon (PostgreSQL)** + **Render (FastAPI + `/mcp`)** + **Vercel (React/Vite)**.

> **Important:** Never commit real secrets or database URLs to GitHub. Configure secrets strictly in the Neon, Render, and Vercel dashboards.

---

## 1. Database — Neon PostgreSQL

1. Create a free project at https://neon.tech (PostgreSQL 16+ recommended).
2. Copy the **connection string** (`postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require`).
   - Twiggy Genie's `app/config.py` automatically converts `postgresql://` and `postgres://` to `postgresql+psycopg://` for `psycopg3` and enables `pool_pre_ping=True`.
3. Optionally test seeding against Neon locally:
   ```powershell
   $env:DATABASE_URL="postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
   cd "E:\New folder\twiggy-genie\backend"
   .\venv\Scripts\python.exe -m app.services.seed
   ```
   Confirm output shows **120 restaurants** and **3,000 dishes**.

---

## 2. Backend & Remote MCP Server — Render

This repository includes [render.yaml](../render.yaml).

1. Push your clean repo to GitHub (confirm `.env`, `venv/`, and `*.db` are **not** committed).
2. In Render (https://dashboard.render.com), click **New → Blueprint** and select `twiggy-genie` (or create a Web Service manually with Root Directory = `backend`).
3. Set these **environment variables** in Render:
   - `DATABASE_URL` = your Neon connection string
   - `JWT_SECRET_KEY` = auto-generated strong random hex string
   - `GEMINI_API_KEY` = active Google AI Studio API key (`https://aistudio.google.com/apikey`)
   - `GEMINI_MODEL` = `gemini-3.5-flash-lite` *(rollback option: `gemini-3.5-flash`)*
   - `ALLOWED_ORIGINS` = `https://<your-vercel-app>.vercel.app` (exact origin, comma-separated if adding preview domains, no trailing slash)
   - `APP_ENV` = `production`
   - `DEBUG` = `false`
   - Startup uses `python -m app.services.seed --if-empty && uvicorn app.main:app --host 0.0.0.0 --port $PORT` so Render cold starts skip re-seeding once all 120 restaurants and 3,000 dishes exist (while still safely filling an empty or incomplete DB).
4. Verify after deploy:
   - `GET https://<your-render-service>.onrender.com/health` → `{"status":"healthy","service":"Twiggy Genie API"}`
   - `POST https://<your-render-service>.onrender.com/api/eval/token` returns `{"token": "..."}`
   - External MCP endpoint: `https://<your-render-service>.onrender.com/mcp`

---

## 3. Frontend — Vercel

This repository includes [frontend/vercel.json](../frontend/vercel.json) so client-side routes (`/home`, `/chat`, `/orders/:id`) work cleanly on direct refresh.

1. In Vercel (https://vercel.com), import the GitHub repo.
2. Set **Root Directory** to `frontend`.
3. Framework preset: **Vite** (`Build Command: npm run build`, `Output Directory: dist`).
4. Add environment variable:
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com` (no trailing slash!)
5. Deploy, then copy the final Vercel URL back into Render's `ALLOWED_ORIGINS` and redeploy Render if needed.

---

## 4. Post-Deployment Checklist (Incognito Browser)

- [ ] Open Vercel URL in an **incognito window**
- [ ] Sign up a new user (Vegetarian + Peanut allergen)
- [ ] Browse `/restaurants/R007` and verify prompt-injection warning banner appears
- [ ] Add `D0001` from `R001` → verify Cart Drawer syncs
- [ ] Open `/chat`, send `"Show my cart"` → verify real `MCP` badge + `Gemini Flash` (with active key)
- [ ] Preview order → confirm → verify order lifecycle & cancellation on `/orders`
- [ ] Test external MCP client connecting to `https://<your-render-service>.onrender.com/mcp` using a token from `POST /api/eval/token`
