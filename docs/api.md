# IntelliDocs AI — API Documentation

Base URL (local development): `http://127.0.0.1:8000` (Interactive Swagger UI: `/docs`).

All protected endpoints require the HTTP header:

```http
Authorization: Bearer <access_token>
```

---

## System

### `GET /health`
Returns non-sensitive service, database, and configuration readiness status.

```json
{
  "status": "ok",
  "service": "IntelliDocs AI",
  "version": "0.1.0",
  "environment": "development",
  "phase": "phase-5-rag",
  "timestamp": "2026-12-07T03:20:00+00:00",
  "checks": {
    "api": "ok",
    "config": "ok",
    "database": "ok",
    "openai_configured": true
  }
}
```

---

## Authentication (`/api/auth`)

- **`POST /api/auth/register`** — Register a user (`name`, `email`, `password` min 8 chars; Argon2id hashed). Returns `201 Created` (`id`, `name`, `email`, `created_at`).
- **`POST /api/auth/login`** — Authenticate (`email`, `password`). Returns `200 OK` with `access_token`, `token_type: "bearer"`, `expires_in`, and `user`.
- **`GET /api/auth/me`** *(Protected)* — Returns the current authenticated user's profile (`200 OK`).

---

## Documents (`/api/documents`, Protected)

- **`POST /api/documents/upload`** — Multipart `file` (`.pdf` or `.txt`, max 20 MB). Validates bytes, extracts pages/text, chunks (~500 tokens, 100 overlap), embeds, and indexes into ChromaDB. Returns `201 Created` (or `200 OK` with `duplicate: true` on matching per-user SHA-256 hash).
- **`GET /api/documents`** — Lists documents owned by the authenticated user.
- **`GET /api/documents/{document_id}`** — Returns document metadata and extracted chunks (`404` if missing or owned by another user).
- **`DELETE /api/documents/{document_id}`** — Deletes ChromaDB vectors first, then PostgreSQL record and local files.

---

## Semantic Retrieval (`/api/retrieval`, Protected)

- **`POST /api/retrieval/search`** — Request: `{"query": "...", "document_ids": [], "top_k": 5, "similarity_threshold": null}`. Returns ranked chunks with `distance` (cosine distance) and `similarity` (`1 - distance`).
- **`GET /api/retrieval/stats`** — Returns user-scoped ChromaDB stats (`collection_name`, `distance_metric`, `user_document_count`, `user_chunk_count`).

---

## RAG Chat (`/api/chat`, Protected)

### `POST /api/chat`
Ask a question grounded strictly in your uploaded documents.

**Request:**
```json
{
  "question": "What is the annual leave policy?",
  "conversation_id": null,
  "document_ids": [],
  "top_k": 5,
  "similarity_threshold": null
}
```

**Response (`200 OK`):**
```json
{
  "conversation_id": "8a1c3f90-1234-4abc-9def-0123456789ab",
  "user_message_id": "11111111-2222-3333-4444-555555555555",
  "assistant_message_id": "66666666-7777-8888-9999-aaaaaaaaaaaa",
  "question": "What is the annual leave policy?",
  "answer": "Full-time employees receive 20 paid days of annual leave per year [HR_Policy.pdf, p. 1].",
  "citations": [
    {
      "document_id": "b19d8f3c-1111-4abc-8def-999999999999",
      "filename": "HR_Policy.pdf",
      "page_number": 1,
      "chunk_id": "b19d8f3c-1111-4abc-8def-999999999999:p1:c0",
      "relevant_excerpt": "Full-time employees receive 20 paid days of annual leave per year."
    }
  ],
  "has_sufficient_context": true,
  "retrieved_chunk_count": 1,
  "model": "gpt-4o-mini",
  "usage": {
    "input_tokens": 220,
    "output_tokens": 24,
    "total_tokens": 244,
    "estimated_cost_usd": 0.0000474
  },
  "created_at": "2026-12-07T03:20:00+00:00"
}
```

> **Note:** For `.txt` documents without page pagination, `page_number` is `null`. When no relevant document chunks are retrieved, `answer` explicitly states that the uploaded documents do not contain sufficient information, `citations` is `[]`, and `has_sufficient_context` is `false`.

---

## Conversations (`/api/conversations`, Protected)

- **`GET /api/conversations`** — Lists all conversations owned by the current user, ordered by `updated_at` descending.
- **`POST /api/conversations`** — Creates an empty conversation (`{"title": "..."}`).
- **`GET /api/conversations/{conversation_id}`** — Returns conversation metadata and chronological messages with persisted `sources`.
- **`DELETE /api/conversations/{conversation_id}`** — Deletes the conversation and cascade-deletes its messages.
