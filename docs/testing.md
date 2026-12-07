# IntelliDocs AI — Comprehensive Testing Guide

This document explains how to run and interpret all automated test suites across the IntelliDocs AI backend, frontend, security isolation layer, and evaluation framework.

---

## 1. Test Categories

### Backend Unit & Security Tests (`backend/tests/`)
All standard unit and API tests use isolated in-memory SQLite + temporary ChromaDB directories and mocked embedding/LLM clients so they execute quickly and deterministically without external API spend:

- **Authentication & Cascade (`test_auth.py`):** Registration, Argon2id hashing, duplicate email `409`, short password `422`, login JWT issuance, `/api/auth/me`, cascade deletion.
- **Document Processing & Sync (`test_documents.py`, `test_vector_sync.py`, `test_vector_deletion.py`):** PDF/TXT extraction, 1-based page metadata, `%PDF-` magic validation, size limits, duplicate SHA-256 detection, chunk overlap, vector sync/reprocessing, safe deletion rollback.
- **Embeddings & Generation (`test_embeddings.py`, `test_generation.py`):** OpenAI & Gemini embedding/LLM clients, missing key `ConfigurationError`, fast-fail quota checks, exponential retries on rate limits/timeouts, token/cost estimation.
- **Retrieval & Prompts (`test_retrieval.py`, `test_prompts.py`, `test_citations.py`, `test_chat.py`):** Top-K bounds, similarity thresholds, token-budgeted context building, empty-retrieval safe refusal, atomic chat persistence, non-fabricated citations (`null` page for TXT).
- **Evaluation & Admin Authorization (`test_evaluation_metrics.py`, `test_evaluation_api.py`):** Known-example IR math, citation rejection checks, deterministic answer & cost checks, `401` unauthenticated / `403` non-admin / `200` admin API guards.
- **Security & Isolation Audit (`test_user_isolation.py`, `test_rag_security.py`, `test_security_phase8.py`):** Cross-user chunk/document/conversation isolation, selected-document authorization checks, untrusted prompt-injection boundaries, zero secret exposure in responses, expired/forged JWT rejection.

### Opt-In Live Integration Tests
Live OpenAI integration tests (`test_live_openai_embedding_integration`, `test_live_openai_responses_api_integration`) are skipped automatically unless explicitly opted in with a funded `OPENAI_API_KEY`.

### Frontend Tests (`frontend/src/tests/`)
Powered by **Vitest + React Testing Library + jsdom** with isolated `fetch` mocks:
- `auth.test.tsx`: Protected route redirects, client-side validation, login flow, logout cleanup.
- `app_full.test.tsx`: New user registration, `DocumentSelector` scoping on `/chat`, `Settings` profile view, and logout.
- `documents.test.tsx`: File extension validation, upload progress/success, API error states, delete confirmation modal.
- `chat.test.tsx`: Chat submission, deduplicated clickable source citations (`/documents?doc=<id>`), conversation switching, conversation deletion, upstream error handling.
- `dashboard_nav.test.tsx`: Real backend statistics, recent items lists, desktop sidebar + mobile navigation.

---

## 2. Running Tests Locally

### Backend Suite
```powershell
cd backend
.\venv\Scripts\python.exe -m pytest -v
```

### Frontend Suite + TypeScript + Production Build
```powershell
cd frontend
npm test
npm run build
```

### Landing Page Verification (Phase 7)
Serve the workspace root (`python -m http.server 8080`) and verify `http://127.0.0.1:8080/index.html` alongside Vite (`http://localhost:5173`) and FastAPI (`http://127.0.0.1:8000/health`).

---

## 3. Known Limitations & Test Boundaries

- Backend unit tests validate database logic using SQLite with foreign keys enabled; PostgreSQL-specific behavior (such as Alembic migrations and `psycopg` connectivity) is verified directly against the local PostgreSQL 17 instance.
- Frontend tests mock HTTP requests using `vi.spyOn(globalThis, "fetch")` and stub `HTMLMediaElement.play`/`pause` in jsdom; end-to-end full-stack verification runs separately against live Vite, FastAPI, PostgreSQL, and ChromaDB.
- Deterministic evaluation mode (`--mode deterministic`) measures offline lexical/n-gram retrieval only and intentionally leaves LLM answer metrics unpopulated (`NOT RUN`) rather than inventing scores.
