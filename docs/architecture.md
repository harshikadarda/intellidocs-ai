# IntelliDocs AI — System Architecture

## 1. High-Level Architecture (Phases 1–5 Implemented)

```text
User (Browser / Swagger / React UI on :5173)
  │
  ▼  Vite Dev Proxy (/api, /health)
FastAPI Backend (:8000)
  ├── GET /health                ──► Config + PostgreSQL Readiness Check
  ├── /api/auth/*                ──► Argon2id + JWT Auth Service ──► PostgreSQL (users)
  ├── /api/documents/*           ──► JWT Guard ──► Ingestion + Embedding + ChromaDB Sync
  ├── /api/retrieval/*           ──► JWT Guard ──► Query Embedding + ChromaDB Search
  ├── /api/chat                  ──► JWT Guard ──► Full RAG Pipeline + Atomic Persistence
  └── /api/conversations/*       ──► JWT Guard ──► Conversation & Message History CRUD
```

## 2. Document Ingestion Workflow (Phase 3 + Phase 4)

```text
Multipart Upload (PDF / TXT)
  │
  ▼
1. File Validation (file_validation.py)
   - Strip directory components (prevent path traversal)
   - Allow only .pdf and .txt extensions
   - Reject 0-byte files and files > MAX_UPLOAD_SIZE_MB (default 20 MB)
   - Verify PDF %PDF- magic header; reject binary NUL bytes in TXT
   - Compute SHA-256 content hash
  │
  ▼
2. Per-User Duplicate Check (document_service.py)
   - Query PostgreSQL documents for (user_id, file_hash, status='completed')
   - If found, return existing document (duplicate=true) without re-storing
  │
  ▼
3. Metadata & Safe Storage (status: pending -> processing)
   - Generate UUID document_id
   - Save file to storage/uploads/{user_id}/{document_id}.{ext}
  │
  ▼
4. Page-Level Extraction (document_extractor.py)
   - PDF: PyMuPDF (fitz) primary, pure-Python pypdf fallback if native DLL blocked
     - Preserves 1-based page numbers
     - Rejects encrypted, corrupted, empty, or image-only scanned PDFs (no fake OCR)
   - TXT: UTF-8 / UTF-8-BOM with cp1252 / latin-1 fallback
  │
  ▼
5. Text Cleaning & Token-Aware Chunking (text_cleaner.py, chunker.py)
   - Unicode NFKC normalization, \r\n -> \n, remove control chars
   - Uses tiktoken (cl100k_base), configurable CHUNK_SIZE_TOKENS=500 & CHUNK_OVERLAP_TOKENS=100
   - Preserves document_id, user_id, filename, page_number, chunk_index, chunk_id
  │
  ▼
6. Embeddings & ChromaDB Vector Sync (vector_sync_service.py)
   - Generate batch embeddings (text-embedding-3-small)
   - Upsert into persistent ChromaDB collection intellidocs_chunks (cosine HNSW)
   - Verify vector count before setting PostgreSQL status='completed'
```

### Windows 11 Compatibility Notes

1. **PyMuPDF & `pypdf`:** On Windows 11 with Application Control enabled, `_mupdf.pyd` may be blocked by OS policy; `document_extractor.py` attempts PyMuPDF first and falls back to pure-Python `pypdf`.
2. **ChromaDB Telemetry:** ChromaDB's optional OTLP gRPC exporter imports `grpc._cython.cygrpc`; `_import_chromadb()` in `vector_store.py` stubs only that unused OTLP exporter if `grpc` fails to load, while running ChromaDB's native Rust engine normally.

## 3. Security Controls

- All `/api/documents/*`, `/api/retrieval/*`, `/api/chat`, and `/api/conversations/*` routes require a valid Bearer JWT (`get_current_user`).
- Every PostgreSQL and ChromaDB query filters strictly by `user_id == current_user.id`; unauthorized lookups return `404` to avoid leaking existence across users.
- Uploaded filenames are never used as disk paths; files are written under UUID-named paths verified with `Path.resolve().is_relative_to(...)`.
- Retrieved document text is treated strictly as untrusted data wrapped in delimiters inside the prompt (`<UNTRUSTED_RETRIEVED_CONTEXT>` / `<<<UNTRUSTED_DOCUMENT_CONTENT ...>>>`) to defend against prompt injection.
- Internal system prompts, API keys, and local filesystem paths are never returned in API responses.

## 4. End-to-End RAG Architecture (Phase 5)

See [docs/rag-pipeline.md](rag-pipeline.md) for the step-by-step RAG flow and [docs/api.md](api.md) for complete endpoint contracts.
