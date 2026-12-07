# IntelliDocs AI — RAG Evaluation Guide

This guide explains how **Phase 8 RAG Evaluation** measures the real performance of IntelliDocs AI's Retrieval-Augmented Generation pipeline in clear, beginner-friendly terms.

---

## 1. Evaluation Architecture

The evaluation runner (`evaluation/evaluate.py`) uses IntelliDocs AI's **actual production pipeline** rather than building a separate toy implementation:

1. **Sample Corpus Ingestion:** Reads PDF and TXT files from `evaluation/sample_documents/` using the real extractors (`extract_pdf_pages`, `extract_txt_pages`), text cleaner (`clean_extracted_text`), and `cl100k_base` token-aware chunker (`chunk_pages`).
2. **Vector Indexing:** Embeds chunks via the active provider (`OpenAIEmbeddingService`, `GeminiEmbeddingService`, or the clearly labeled offline `DeterministicEvalEmbedder`) and stores them in an isolated ChromaDB evaluation collection scoped by vector dimension (`intellidocs_eval_phase8_d<dim>`).
3. **Question Execution:** Runs each question in `evaluation/questions.json` (`55` questions), retrieving top-K chunks, constructing bounded untrusted context (`build_context`), assembling hardened prompts (`build_rag_prompt`), calling the active LLM when credentials exist, and validating citations (`format_citations`, `validate_rag_answer`).
4. **Metrics & Report Generation:** Computes retrieval, answer quality, citation accuracy, latency, and token/cost reports and saves them to `evaluation/results/`.

---

## 2. Dataset Format & Ground-Truth Creation

`evaluation/questions.json` contains **55 ground-truth questions** traced directly to five original corpus documents:

- `hr_policy.txt` (probation, leave, hybrid work, reimbursements, learning stipend)
- `engineering_handbook.txt` (PR workflow, coverage thresholds, incident SLAs, on-call, API deprecation)
- `security_compliance.txt` (MFA, session timeouts, encryption, CVSS SLAs, audit logs, prompt injection rules)
- `product_release_notes.txt` (formats, chunking, ChromaDB metadata rules, API tiers)
- `quarterly_project_report.pdf` (3-page PDF testing page-accurate citations across Pages 1, 2, and 3)

Each question records:
- `question_id`, `question`, `expected_answer`
- `expected_document`, `expected_documents`, `expected_page_number` (`null` for TXT, 1-based `int` for PDF)
- `relevant_chunk_ids` (deterministic UUIDv5 chunk IDs matching the ingested chunks)
- `expected_facts` (key numbers/phrases verified against chunk text)
- `category` (`simple_factual`, `multi_sentence`, `numerical`, `policy_condition`, `cross_document`, `unanswerable`)
- `difficulty` (`easy`, `medium`, `hard`) and `unanswerable` (`true`/`false`)

---

## 3. Retrieval Metrics (`evaluation/metrics.py`)

- **Recall@K (`Recall@1`, `Recall@3`, `Recall@5`):** Out of all relevant ground-truth chunks for a question, what fraction appeared within the top `K` search results? Higher means fewer missed facts.
- **Precision@K:** Out of the top `K` chunks returned, what fraction were actually relevant? Because single-fact queries often have `1` relevant chunk while `top_k = 5`, maximum possible Precision@5 for a single-chunk answer is `1 / 5 = 0.20`.
- **Mean Reciprocal Rank (MRR):** Measures how close to rank #1 the first relevant chunk appears (`1/rank`, averaged across answerable queries). `1.0` means the very first result is always relevant.
- **Context Relevance:** Combines chunk precision and expected-fact coverage inside retrieved context (`0.0` to `1.0`).

---

## 4. Answer Quality Evaluation (`evaluation/answer_evaluator.py`)

- **Deterministic Evaluation (Default, Reproducible):**
  - **Faithfulness:** Measures whether content words and numeric values in the generated answer appear in the retrieved chunks (penalizing unsupported numbers) and checks proper refusal on `unanswerable` questions.
  - **Answer Relevance:** Measures ground-truth fact recall and overlap with `expected_answer`.
  - **Context Utilization:** Measures what fraction of retrieved ground-truth facts were surfaced in the final answer.
- **Optional Decoupled LLM Judge (`--use-llm-judge`):**
  - Implemented as `LLMJudgeEvaluator`, completely separate from `backend/app/services/rag_service.py`.
  - Records `judge_model`, `judge_input_tokens`, `judge_output_tokens`, and `judge_estimated_cost_usd`.
  - **Known Limitation:** LLM judges are probabilistic, can favor longer answers, and must never be treated as absolute ground truth.

---

## 5. Citation Verification (`evaluation/citation_evaluator.py`)

A citation never passes just because it looks well-formatted. Every citation is verified against corpus metadata and retrieved chunks:
1. `document_id` exists in the ingested evaluation corpus.
2. `filename` matches the canonical filename.
3. `chunk_id` exists inside the chunks actually retrieved for that query.
4. `page_number` is `null` for `.txt` files and equals the chunk's 1-based page for `.pdf` files.
5. `relevant_excerpt` matches a normalized substring of the actual chunk text.

---

## 6. Latency, Tokens & Cost (`evaluation/config.py`)

Per-query measurements record wall-clock latency (`time.perf_counter()`) in milliseconds for:
- `query_embedding_ms`
- `vector_retrieval_ms`
- `llm_generation_ms`
- `total_response_ms` (and p95 latency)

Token counts come **only** from provider-reported usage metadata (`input_tokens`, `output_tokens`, `total_tokens`). Pricing is configured centrally in `evaluation/config.py` (`DEFAULT_MODEL_PRICING`) with environment overrides. If usage or pricing is absent, the output explicitly labels `missing_usage_data` or `missing_pricing_config` rather than guessing.

---

## 7. Running Evaluation Locally

### CLI Execution (from repository root)
```powershell
# Auto mode (uses live AI provider if configured in .env, otherwise deterministic retrieval fallback)
.\backend\venv\Scripts\python.exe evaluation\evaluate.py

# Strictly offline deterministic retrieval evaluation (marks LLM generation as NOT RUN)
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode deterministic

# Explicit live evaluation with optional decoupled LLM judge
.\backend\venv\Scripts\python.exe evaluation\evaluate.py --mode live --use-llm-judge
```

### Protected API Execution (Admin Only)
- `POST /api/evaluation/run` — Requires authenticated admin user (`users.is_admin = true`); non-admins receive `403 Forbidden`.
- `GET /api/evaluation/results` — Returns stored summary and metric files safely without exposing user-private documents.

### Interpreting Output Files (`evaluation/results/`)
- `evaluation_summary.json` — Overall configuration, metrics, skipped stages, and any errors.
- `retrieval_metrics.json` — Recall@1/3/5, Precision@K, MRR, and Context Relevance.
- `answer_metrics.json` — Faithfulness, relevance, context utilization, and refusal accuracy (`null` / `NOT RUN` when LLM did not execute).
- `citation_metrics.json` — Structural citation accuracy, PDF page hit rate, and document hit rate.
- `performance_metrics.json` — Mean/p95 latencies, provider-reported tokens, and estimated USD cost.
- `evaluation_results.csv` — Per-question trace table for inspecting individual misses or latency outliers.
