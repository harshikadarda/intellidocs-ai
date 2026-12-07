# IntelliDocs AI

**Your Documents. One Intelligent Assistant.**

IntelliDocs AI is a full-stack Retrieval-Augmented Generation (RAG) document assistant that lets authenticated users upload PDF and TXT documents, inspect token-aware extracted chunks, and ask grounded questions answered strictly from their own files with verifiable source citations and persistent conversation memory.

---

## Live Deployment

- **Web Application:** https://intellidocs-ai-eight.vercel.app
- **Backend API & Swagger Docs:** https://intellidocs-ai-backend-etd9.onrender.com/docs
- **Backend Health Endpoint:** https://intellidocs-ai-backend-etd9.onrender.com/health


---

## Visual Preview

### Workspace Dashboard
![IntelliDocs AI Dashboard](screenshots/app-dashboard-1440x820.png)

### Authentication Stage
![IntelliDocs AI Sign In](screenshots/app-login-1440x820.png)

### Standalone Landing Page (`index.html`)
![IntelliDocs AI Landing Page](screenshots/landing-desktop-1505x700.png)

---

## What IntelliDocs AI Does

- **Document Ingestion & Validation:** Accepts `.pdf` and `.txt` files (up to 20 MB by default), validates actual file content headers (`%PDF-`) and encoding (`UTF-8` / `cp1252`), blocks path-traversal filenames, and prevents duplicate re-indexing per user via SHA-256 hashing.
- **1-Based Page Extraction & Chunking:** Extracts PDF text with 1-based page numbers via PyMuPDF (with pure-Python `pypdf` fallback), cleans whitespace/control characters, and splits content using `tiktoken` (`cl100k_base`) into 500-token chunks with 100-token overlap.
- **Grounded Semantic Retrieval & Citations:** Embeds queries and retrieves top-K relevant chunks filtered strictly by authenticated `user_id` and optional selected `document_ids`. Wraps retrieved text in `<UNTRUSTED_RETRIEVED_CONTEXT>` delimiters to mitigate prompt injection, refuses to answer when context is insufficient, and maps every answer back to compact clickable source links (`Page N` for PDFs, `null` / no page number for TXT).
- **Persistent Multi-Conversation Workspace:** Saves conversation threads and cited message histories atomically in PostgreSQL, allowing users to revisit prior Q&A sessions or delete documents alongside their stored vectors and file artifacts.
- **Built-In RAG Evaluation Suite:** Benchmarks retrieval (`Recall@1/3/5`, `Precision@K`, `MRR`, `Context Relevance`), deterministic faithfulness/relevance/refusal accuracy, strict chunk-level citation provenance, latency breakdown, and provider-reported token cost across a traceable 55-question corpus.

---

## Technology Stack

| Layer | Technology |
|---|---|
| **Frontend App** | React 18, TypeScript, Vite, React Router, Lucide Icons, Custom CSS Design System |
| **Standalone Landing Page** | Self-contained HTML/CSS/WAAPI choreography (`index.html`) with SVG LUT video grading |
| **Backend API** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, Uvicorn |
| **Authentication & Security** | Argon2id password hashing, JWT Bearer auth, per-user DB/vector isolation, admin-gated evaluation endpoints |
| **Databases & File Storage** | PostgreSQL (Local / Supabase), Private Supabase Storage (`STORAGE_BACKEND=supabase`), ChromaDB (local dev) & Supabase `pgvector` (production) |
| **AI Providers** | Configurable OpenAI (`text-embedding-3-small`, Responses API) or Google Gemini (`gemini-embedding-001`, `gemini-3.5-flash-lite`) |
| **Hosting** | Vercel Hobby (Frontend), Render Free Web Service (Backend), Supabase Free Tier (Postgres, Storage, pgvector) |

---

## Documentation

- **System Architecture & Security:** [docs/architecture.md](docs/architecture.md)
- **REST API Reference:** [docs/api.md](docs/api.md) (or interactive Swagger UI at `/docs`)
- **RAG Pipeline Guide:** [docs/rag-pipeline.md](docs/rag-pipeline.md)
- **RAG Evaluation Guide:** [docs/evaluation.md](docs/evaluation.md)
- **Testing Guide:** [docs/testing.md](docs/testing.md)
- **Production Deployment Guide (Render + Vercel + Supabase):** [docs/deployment.md](docs/deployment.md)

---

## Repository Structure

```text
intellidocs-ai/
├── index.html          # Standalone HTML/CSS/WAAPI landing page
├── render.yaml         # Render Free Web Service blueprint
├── vercel.json         # Root Vercel static hosting configuration
├── frontend/           # React + TypeScript + Vite application (+ frontend/vercel.json)
├── backend/            # FastAPI backend, SQLAlchemy models, Alembic migrations & pytest suite
├── evaluation/         # 55-question corpus, retrieval/answer/citation evaluators & JSON/CSV reports
├── docs/               # Architecture, API, RAG, evaluation, testing & deployment guides
├── screenshots/        # Verified landing page and workspace screenshots
├── .env.example        # Environment variable template (no secrets)
├── .gitignore
└── LICENSE
```

---

## Local Development Setup

### 1. Environment Variables
Copy `.env.example` to `.env` in the repository root and configure your database URL and AI provider credentials (`OPENAI_API_KEY` or `GEMINI_API_KEY`):

```powershell
Copy-Item .env.example .env
```

### 2. PostgreSQL & Migrations
Start PostgreSQL and apply Alembic migrations:

```powershell
cd backend
.\venv\Scripts\python.exe -m alembic upgrade head
```

### 3. Run the Backend (FastAPI)

```powershell
cd backend
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify readiness at `http://127.0.0.1:8000/health` and Swagger docs at `http://127.0.0.1:8000/docs`.

### 4. Run the Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser (or serve root `index.html` on `http://127.0.0.1:8080/index.html` via `python -m http.server 8080`).

---

## Running Tests & Evaluation

```powershell
# Backend unit, security, deployment adapter & evaluation API tests
cd backend
.\venv\Scripts\python.exe -m pytest -v

# Frontend unit tests & TypeScript/Vite production build
cd ..\frontend
npm test
npm run build

# Offline deterministic retrieval benchmark or live provider RAG evaluation (from repo root)
cd ..
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode deterministic
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode live
```
