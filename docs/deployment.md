# IntelliDocs AI — Production Deployment Guide (Free Tier, No Docker)

This guide walks step-by-step through deploying **IntelliDocs AI** cleanly using free hosting tiers with zero Docker requirements:

- **Database, File Storage & Vector Store:** Supabase Free Tier (PostgreSQL + Private Storage + `pgvector`)
- **Backend API:** Render Free Web Service (FastAPI + Uvicorn)
- **Frontend App & Standalone Landing Page:** Vercel Hobby (2 independent projects from 1 GitHub repo)

---

## 1. Architecture Overview

- **Root Landing Page (`index.html` -> Vercel Project A):** Serves the standalone fullscreen crimson/black landing page with zero build step and redirects CTAs (`Explore AI`, `Try IntelliDocs`) to your deployed Vercel React App URL.
- **React Application (`frontend/` -> Vercel Project B):** Vite SPA built with `npm run build`, using `frontend/vercel.json` for client-side routing (`/(.*) -> /index.html`) and `VITE_API_BASE_URL` pointing to Render.
- **FastAPI Backend (`backend/` -> Render Web Service):** Runs Alembic migrations (`alembic upgrade head`) and starts `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- **Supabase PostgreSQL + Storage + pgvector:**
  - Stores relational tables (`users`, `documents`, `conversations`, `messages`) and `document_vectors` (`pgvector` cosine similarity, preserving `1536`-dim OpenAI or `3072`-dim Gemini embeddings).
  - Stores uploaded PDFs/TXT files and chunk JSONs inside a **private** Supabase Storage bucket (`intellidocs-documents`) under `uploads/{user_id}/{document_id}.{ext}` and `chunks/{user_id}/{document_id}.json`.

---

## 2. Step-by-Step Supabase Setup

1. Create a free project on [Supabase](https://supabase.com/).
2. **Database URL:** Go to **Project Settings → Database → Connection String → URI** and copy the **Transaction Pooler** string (port `6543`):
   - Format: `postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres`
   - Note: `backend/app/database/session.py` automatically configures `sslmode=require` and `prepare_threshold=None` for PgBouncer transaction pooler compatibility.
3. **Storage Bucket:** Go to **Storage → New bucket**:
   - Name: `intellidocs-documents`
   - **Public bucket:** **OFF** (keep private!).
4. **API Credentials:** Go to **Project Settings → API** and note:
   - `SUPABASE_URL` (`https://<project-ref>.supabase.co`)
   - `SUPABASE_SERVICE_ROLE_KEY` (keep strictly secret on Render backend; **never** put this in `frontend/`).

---

## 3. Step-by-Step GitHub Preparation

Ensure `.env`, `storage/`, `backend/venv/`, and `frontend/node_modules/` remain excluded via `.gitignore`. Verify no API keys or passwords appear in tracked files before pushing to GitHub.

```powershell
git init
git status
# Confirm .env is NOT listed before committing and pushing to your GitHub repo
```

---

## 4. Step-by-Step Render Backend Deployment

You can either click **New → Blueprint** on [Render](https://render.com/) using `render.yaml`, or create a **New Web Service** manually connected to your GitHub repo:

- **Root Directory:** `backend`
- **Runtime:** Python (`3.12.10` via `backend/.python-version`)
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Instance Type:** Free

### Required Render Environment Variables
Set these in **Render Dashboard → Environment** (never commit values to Git):

| Variable | Example / Notes |
|---|---|
| `APP_ENV` | `production` |
| `DEBUG` | `false` |
| `AI_PROVIDER` | `gemini` or `openai` |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | Your active AI provider secret |
| `DATABASE_URL` | Supabase PostgreSQL Transaction Pooler URI |
| `DB_SSL_MODE` | `require` |
| `STORAGE_BACKEND` | `supabase` |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase `service_role` key (backend only) |
| `SUPABASE_STORAGE_BUCKET` | `intellidocs-documents` |
| `VECTOR_STORE_BACKEND` | `pgvector` |
| `PGVECTOR_TABLE_NAME` | `document_vectors` |
| `JWT_SECRET_KEY` | Strong random 32+ char secret |
| `FRONTEND_URL` | Deployed Vercel React App URL (`https://<app>.vercel.app`) |
| `LANDING_PAGE_URL` | Deployed Vercel Landing URL (`https://<landing>.vercel.app`) |
| `CORS_ORIGINS` | Comma-separated exact origins: `https://<app>.vercel.app,https://<landing>.vercel.app` |

> **Admin Account Note:** Registered accounts default to `is_admin = false`. To promote your own admin account for `/api/evaluation/*`, run in Supabase SQL Editor:
> `UPDATE users SET is_admin = true WHERE email = 'you@example.com';`

---

## 5. Step-by-Step Vercel Deployment (Two Independent Projects)

Deploy the same GitHub repository to two free Vercel Hobby projects:

### Project A — React Application (`frontend/`)
1. **New Project → Import Git Repository**
2. **Root Directory:** `frontend`
3. **Framework Preset:** `Vite` (`buildCommand`: `npm run build`, `outputDirectory`: `dist`, SPA routing configured by `frontend/vercel.json`)
4. **Environment Variables:**
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com` (no trailing slash)
   - Never add `OPENAI_API_KEY`, `GEMINI_API_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, or `JWT_SECRET_KEY` here.

### Project B — Standalone Landing Page (`index.html`)
1. **New Project → Import Git Repository**
2. **Root Directory:** `./` (repository root)
3. **Framework Preset:** `Other` (no build command; serves root `index.html` cleanly with `vercel.json`)
4. Before pushing, set your deployed React App URL and contact address in root `index.html`:
   ```html
   <meta name="intellidocs-app-url" content="https://<your-react-app>.vercel.app/dashboard">
   <meta name="intellidocs-contact-url" content="mailto:your-email@example.com">
   ```

---

## 6. Free-Tier & Production Limitations

- **Render Free Cold Starts:** Render Free Web Services spin down after 15 minutes of inactivity, causing initial wake requests to take ~30–60 seconds.
- **No `pgvector` HNSW >2000 Dimensions:** `document_vectors` uses untyped `vector` to support both OpenAI (`1536`) and Gemini (`3072`) embeddings cleanly with exact cosine distance (`<=>`). If scaling beyond ~50k chunks on `3072` dims, switch to `halfvec` indexing or a fixed `<=2000`-dim embedding model.
- **Supabase Free Limits:** 500 MB database storage, 1 GB file storage, and automatic pause after 7 days of zero traffic on free tier.
- **CORS Exact Matching:** Ensure `CORS_ORIGINS` on Render matches the deployed Vercel origin (`https://...vercel.app`) with no trailing slash.
