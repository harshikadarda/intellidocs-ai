# IntelliDocs AI

**Your Documents. One Intelligent Assistant.**

An AI-powered document intelligence platform using Retrieval-Augmented Generation (RAG), LLMs, embeddings, semantic search, FastAPI, React, and vector databases.

## Current Project Status

- **Phase 1 — Project Foundation (Verified):** Monorepo structure, Python FastAPI backend with configuration validation and `GET /health`, React + TypeScript + Vite frontend connected to the backend, environment templates, and standalone root `index.html` entry shell.
- **Phase 2 — Database & Authentication (Verified):** PostgreSQL 17 local instance (`intellidocs`), SQLAlchemy ORM (`users`, `documents`, `conversations`, `messages`), Alembic migrations (`0001_initial_schema`), Argon2id password hashing, JWT authentication, and `/api/auth/register`, `/api/auth/login`, `/api/auth/me`.
- **Phase 3 — Document Processing (Verified):** Protected PDF & TXT upload (`POST /api/documents/upload`), content & size validation, SHA-256 per-user deduplication, 1-based PDF page extraction (PyMuPDF with pure-Python `pypdf` fallback for Windows Application Control compatibility), TXT encoding handling, text cleaning, token-aware chunking (`tiktoken` `cl100k_base`, 500 tokens / 100 overlap), PostgreSQL status tracking (`pending` → `processing` → `completed` / `failed`), document listing/inspection/deletion, and strict cross-user ownership isolation.
- **Phase 4 — Embeddings & Vector Database (Verified with Mocked OpenAI / Live ChromaDB & PostgreSQL):** Batch OpenAI `text-embedding-3-small` embedding service with retry/validation, persistent ChromaDB (`intellidocs_chunks`, cosine HNSW), vector sync & safe deletion cleanup, user-isolated `POST /api/retrieval/search` and `GET /api/retrieval/stats`.
- **Phase 5 — Complete RAG Pipeline (Verified):** End-to-end grounded Q&A (`POST /api/chat`) and conversation history (`GET/POST/DELETE /api/conversations`), bounded context construction, prompt-injection delimiters, OpenAI Responses API & Gemini support with token/cost tracking, verified source citations (`page_number: null` for TXT, 1-based for PDF), empty-context refusal, and atomic PostgreSQL message persistence.
- **Phase 6 — Complete React Application (Verified):** Full React + TypeScript + Vite SaaS workspace (`Dashboard`, `Documents`, `Chat`, `Settings`, `Login`, `Register`) with React Context JWT auth, centralized Fetch error/timeout handling, compact deduplicated file citations linking to `/documents?doc=<id>`, responsive navigation, and obsidian/crimson video UI styling.
- **Phase 7 — Standalone Landing Page (Verified):** Self-contained root [index.html](index.html) preserving the 3-canvas `--s` scaling architecture (`1505×700`, `900×1200`, `430×620`), synchronized CloudFront background video, exact `#grade`/`#grade2` SVG LUT filters, WAAPI entrance choreography, mobile burger accordions, reduced-motion support, and direct links to the React app.
- **Phase 8 — Evaluation & Comprehensive Testing (Completed):** 55-question traceable dataset (`evaluation/questions.json`) with 5 sample corpus files (TXT + 3-page PDF), Recall@1/3/5, Precision@K, MRR, context relevance, strict citation verification, deterministic & optional decoupled LLM judge answer evaluation, latency/cost tracking, admin-protected `/api/evaluation/run` & `/api/evaluation/results` endpoints (`is_admin` migration `0002`), security/isolation audit tests, and expanded frontend/backend test suites.
- **Phase 9 — Production Deployment Preparation (Code & Config Ready; Awaiting User Platform Setup):** Added Supabase PostgreSQL connection pooling/SSL support (`prepare_threshold=None`), private Supabase Storage backend (`backend/app/services/storage_service.py`), Supabase `pgvector` store (`backend/app/services/pgvector_store.py` + migration `0003`), Render blueprint (`render.yaml`, `backend/.python-version`), Vercel routing (`vercel.json`, `frontend/vercel.json`), configurable landing-page `APP_URL`, and `docs/deployment.md`.

## Documentation

- **System Architecture & Security:** [docs/architecture.md](docs/architecture.md)
- **REST API Reference:** [docs/api.md](docs/api.md) (or interactive Swagger UI at `http://127.0.0.1:8000/docs`)
- **RAG Pipeline Guide:** [docs/rag-pipeline.md](docs/rag-pipeline.md)
- **RAG Evaluation Guide:** [docs/evaluation.md](docs/evaluation.md)
- **Testing Guide:** [docs/testing.md](docs/testing.md)
- **Production Deployment Guide (Render + Vercel + Supabase):** [docs/deployment.md](docs/deployment.md)

## Document Ingestion Pipeline

See [docs/architecture.md](docs/architecture.md) for the full ingestion diagram and security model:

1. **Validation & Hashing:** Extension check (`.pdf`, `.txt`), 20 MB size limit, `%PDF-` magic-header / binary-byte check, path-traversal sanitization, and SHA-256 digest.
2. **Deduplication & Metadata:** Per-user SHA-256 lookup in PostgreSQL `documents`; new files track status `pending` → `processing` → `completed` (or `failed`).
3. **Extraction & Cleaning:** 1-based page extraction via PyMuPDF (falling back to `pypdf` when OS policy blocks native `.pyd` DLLs) and UTF-8/`cp1252` TXT decoding, followed by whitespace/control-character normalization preserving paragraphs.
4. **Token-Aware Chunking:** `tiktoken` (`cl100k_base`) splitting into ~500-token windows with 100-token overlap while preserving `document_id`, `user_id`, `filename`, `page_number`, `chunk_index`, and `chunk_id`.

## Monorepo Structure

```text
intellidocs-ai/
├── index.html          # Standalone landing-page entry point
├── frontend/           # React + TypeScript + Vite application
├── backend/            # FastAPI + Python 3.12 backend
├── evaluation/         # RAG evaluation scripts and datasets
├── docs/               # Architecture, API, and RAG documentation
├── screenshots/        # Verified UI screenshots
├── .env.example        # Environment variable template
├── .gitignore
└── LICENSE
```

## Quick Start (Phase 2)

### 1. Environment Setup

Copy `.env.example` to `.env` in the repository root and customize values if needed:

```powershell
Copy-Item .env.example .env
```

### 2. PostgreSQL 17 (Local Windows Instance)

Start PostgreSQL 17 (installed under `%LOCALAPPDATA%\PostgreSQL`) and apply migrations:

```powershell
& "$env:LOCALAPPDATA\PostgreSQL\pgsql\bin\pg_ctl.exe" -D "$env:LOCALAPPDATA\PostgreSQL\data17" -l "$env:LOCALAPPDATA\PostgreSQL\postgresql17.log" -o "-p 5432" start
cd backend
.\venv\Scripts\python.exe -m alembic upgrade head
```

### 3. Backend (FastAPI)

```powershell
cd backend
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify health endpoint: `GET http://127.0.0.1:8000/health` (confirm `checks.database == "ok"`).

### 4. Frontend (React + Vite)

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173` in your browser (or serve root `index.html` on `http://127.0.0.1:8080/index.html`).

## Running Tests & RAG Evaluation

```powershell
# Backend tests (unit + security + evaluation API)
cd backend
.\venv\Scripts\python.exe -m pytest -v

# Frontend unit tests & production build
cd frontend
npm test
npm run build

# Phase 8 RAG Evaluation (from repo root)
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode deterministic
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode live
```
