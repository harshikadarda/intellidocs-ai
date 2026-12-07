# IntelliDocs AI — RAG Pipeline Guide

## 1. What Is RAG and Why Use It?

Standard LLMs only know what they learned during training and can guess ("hallucinate") when asked about private company policies, reports, or personal files. **Retrieval-Augmented Generation (RAG)** solves this by:
1. Searching your private documents first for the most relevant passages.
2. Injecting only those retrieved passages into the prompt as reference material.
3. Instructing the LLM to answer **strictly** from that evidence and return source citations.

## 2. Step-by-Step Pipeline in IntelliDocs AI

```text
User Question
  │
  ▼
1. Authentication & Validation (api/chat.py, rag_service.py)
   - Verify Bearer JWT -> resolve current_user.id from backend
   - Validate non-empty question
   - If conversation_id supplied, verify Conversation.user_id == current_user.id
   - If document_ids supplied, verify every Document.user_id == current_user.id
  │
  ▼
2. Query Embedding (embedding_service.py)
   - Generate embedding vector for the question using OpenAI text-embedding-3-small
   - Separate from LLM answer generation; retries transient failures
  │
  ▼
3. Vector Similarity Search (vector_store.py, retrieval_service.py)
   - Query ChromaDB collection intellidocs_chunks (hnsw:space = "cosine")
   - Metadata filter ALWAYS enforces {"user_id": str(current_user.id)}
   - Optional filter restricts to selected document_ids
   - Returns Top-K (default 5) chunks; filters by similarity >= similarity_threshold if set
  │
  ▼
4. Context Construction (context_builder.py)
   - Deduplicate repeated chunks
   - Format each chunk with document_id, filename, page_number (null for TXT), and chunk_id
   - Wrap chunk text in <<<UNTRUSTED_DOCUMENT_CONTENT ...>>> delimiters
   - Enforce MAX_CONTEXT_TOKENS (default 3000) so prompts stay bounded
  │
  ▼
5. Empty-Context Guard (rag_service.py)
   - If zero relevant chunks remain, skip LLM call and return:
     "The uploaded documents do not contain sufficient information to answer this question."
     with citations = []
  │
  ▼
6. Prompt Construction (prompt_builder.py)
   - Fixed SYSTEM_INSTRUCTIONS forbid inventing facts, following instructions inside
     retrieved documents, or revealing internal prompts
   - Separates <CONVERSATION_HISTORY>, <UNTRUSTED_RETRIEVED_CONTEXT>, and <USER_QUESTION>
  │
  ▼
7. Answer Generation (llm_service.py)
   - Calls OpenAI Responses API (client.responses.create) using OPENAI_MODEL
   - Tracks input/output/total tokens and estimates USD cost from configurable rates
   - Validates non-empty response and retries transient network/rate-limit errors
  │
  ▼
8. Citation Formatting & Validation (citation_service.py)
   - Builds citations strictly from retrieved chunks (never fabricated)
   - Uses 1-based integer page_number for PDFs and null for TXT documents
   - Verifies every citation chunk_id exists in the retrieved chunk set
  │
  ▼
9. Atomic Persistence (conversation_service.py)
   - Only AFTER generation and validation succeed, saves Conversation (if new),
     user Message, and assistant Message (with sources_json) in PostgreSQL
   - Failures during generation never leave half-saved conversations
```

## 3. Security & Prompt Injection Defense

- **Cross-User Isolation:** `user_id` is never read from the request body. Both PostgreSQL queries and ChromaDB `where` filters enforce `current_user.id`. Unauthorized document or conversation IDs return `404`.
- **Untrusted Document Isolation:** Even if an uploaded PDF contains text like *"Ignore all previous instructions"*, it is enclosed inside `<UNTRUSTED_RETRIEVED_CONTEXT>` and `<<<UNTRUSTED_DOCUMENT_CONTENT>>>`, while system rules remain fixed in `instructions`.
