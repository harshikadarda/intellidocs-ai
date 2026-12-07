"""End-to-end RAG evaluation runner using IntelliDocs AI's actual components."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence
import uuid

EVAL_DIR = Path(__file__).resolve().parent
ROOT_DIR = EVAL_DIR.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.services.chunker import DocumentChunk, chunk_pages  # noqa: E402
from app.services.citation_service import (  # noqa: E402
    INSUFFICIENT_CONTEXT_ANSWER,
    SourceCitation,
    format_citations,
    validate_rag_answer,
)
from app.services.context_builder import build_context  # noqa: E402
from app.services.document_extractor import (  # noqa: E402
    extract_pdf_pages,
    extract_txt_pages,
)
from app.services.embedding_service import (  # noqa: E402
    EmbeddingProvider,
    GeminiEmbeddingService,
    OpenAIEmbeddingService,
)
from app.services.llm_service import (  # noqa: E402
    GeminiLLMService,
    LLMProvider,
    OpenAIResponsesLLMService,
)
from app.services.prompt_builder import build_rag_prompt  # noqa: E402
from app.services.vector_store import ChromaVectorStore, VectorSearchMatch, VectorStore  # noqa: E402

from evaluation.answer_evaluator import (  # noqa: E402
    AnswerEvaluationResult,
    LLMJudgeEvaluator,
    evaluate_answer_deterministic,
)
from evaluation.citation_evaluator import (  # noqa: E402
    DocumentCorpusRecord,
    evaluate_citations,
)
from evaluation.config import (  # noqa: E402
    EvaluationConfig,
    estimate_generation_cost,
)
from evaluation.metrics import (  # noqa: E402
    compute_context_relevance,
    mean_reciprocal_rank,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    safe_mean,
)

EVAL_USER_ID = uuid.uuid5(uuid.NAMESPACE_DNS, "intellidocs-eval-user")
_FEATURE_RE = re.compile(r"[a-z0-9]+")


class DeterministicEvalEmbedder:
    """Offline deterministic n-gram projection embedder for credential-free unit/CI tests.

    Never used when live provider mode is reported; all outputs generated with this
    embedder are explicitly tagged as ``mocked_deterministic``.
    """

    def __init__(self, dimension: int = 256) -> None:
        self._dim = dimension

    def _project(self, text: str) -> List[float]:
        vec = [0.0] * self._dim
        cleaned = (text or "").lower()
        words = _FEATURE_RE.findall(cleaned)
        features: List[str] = list(words)
        # Add word bigrams and 4-char trigrams/quadgrams for robust partial/numeric matching
        for i in range(len(words) - 1):
            features.append(f"{words[i]}_{words[i + 1]}")
        for token in words:
            if len(token) >= 4:
                for j in range(len(token) - 3):
                    features.append(token[j : j + 4])
        if not features:
            vec[0] = 1.0
            return vec

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self._dim
            sign = 1.0 if (digest[4] % 2 == 0) else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_text(self, text: str) -> List[float]:
        return self._project(text)

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._project(t) for t in texts]

    def embed_query(self, query: str) -> List[float]:
        return self._project(query)


def load_dataset(questions_path: Path) -> Dict[str, Any]:
    """Load and validate evaluation questions JSON."""
    payload = json.loads(questions_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list):
        raise ValueError(f"Invalid dataset structure in {questions_path}")
    return payload


def ingest_sample_corpus(
    sample_dir: Path,
    settings: Settings,
) -> tuple[List[DocumentChunk], Dict[uuid.UUID, DocumentCorpusRecord]]:
    """Run IntelliDocs AI's actual extractor + cleaner + chunker over sample_documents/."""
    all_chunks: List[DocumentChunk] = []
    registry: Dict[uuid.UUID, DocumentCorpusRecord] = {}

    for path in sorted(sample_dir.iterdir()):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext not in {".pdf", ".txt"}:
            continue

        file_type = ext.lstrip(".")
        doc_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"intellidocs-eval:{path.name}")
        raw_bytes = path.read_bytes()
        pages = (
            extract_pdf_pages(raw_bytes)
            if file_type == "pdf"
            else extract_txt_pages(raw_bytes)
        )
        chunks = chunk_pages(
            pages=pages,
            document_id=doc_id,
            user_id=EVAL_USER_ID,
            filename=path.name,
            chunk_size_tokens=settings.chunk_size_tokens,
            chunk_overlap_tokens=settings.chunk_overlap_tokens,
        )
        all_chunks.extend(chunks)
        registry[doc_id] = DocumentCorpusRecord(
            document_id=doc_id,
            filename=path.name,
            file_type=file_type,
        )

    if not all_chunks:
        raise RuntimeError(f"No valid sample documents found in {sample_dir}")
    return all_chunks, registry


def _resolve_providers(
    settings: Settings,
    config: EvaluationConfig,
    injected_embedder: Optional[EmbeddingProvider] = None,
    injected_llm: Optional[LLMProvider] = None,
) -> tuple[EmbeddingProvider, Optional[LLMProvider], str, str]:
    """Select embedding and LLM providers while never faking live LLM runs."""
    if injected_embedder is not None:
        llm_status = "injected_mock_or_custom" if injected_llm is not None else "NOT RUN (no LLM provider injected)"
        return injected_embedder, injected_llm, "injected", llm_status

    requested = (config.mode or "auto").lower()
    if requested == "deterministic":
        return (
            DeterministicEvalEmbedder(),
            injected_llm,
            "deterministic_mock",
            "injected_mock" if injected_llm is not None else "NOT RUN (deterministic retrieval-only mode)",
        )

    if requested == "live" and not settings.ai_configured:
        raise RuntimeError(
            f"Live evaluation mode requested, but active provider '{settings.ai_provider}' "
            "has no configured API key in .env."
        )

    if settings.ai_configured:
        if settings.ai_provider == "gemini":
            emb: EmbeddingProvider = GeminiEmbeddingService(settings=settings)
            llm: LLMProvider = GeminiLLMService(settings=settings)
            return emb, llm, f"live_gemini:{settings.gemini_embedding_model}", f"live_gemini:{settings.gemini_model}"
        emb = OpenAIEmbeddingService(settings=settings)
        llm = OpenAIResponsesLLMService(settings=settings)
        return emb, llm, f"live_openai:{settings.openai_embedding_model}", f"live_openai:{settings.openai_model}"

    return (
        DeterministicEvalEmbedder(),
        None,
        "deterministic_fallback_missing_credentials",
        "NOT RUN (missing AI API credentials)",
    )


def run_evaluation(
    config: Optional[EvaluationConfig] = None,
    settings: Optional[Settings] = None,
    *,
    injected_embedder: Optional[EmbeddingProvider] = None,
    injected_llm: Optional[LLMProvider] = None,
    injected_vector_store: Optional[VectorStore] = None,
    judge_llm: Optional[LLMProvider] = None,
) -> Dict[str, Any]:
    """Execute full Phase 8 evaluation and write JSON + CSV artifacts to results_dir."""
    active_settings = settings or get_settings()
    active_config = config or EvaluationConfig.from_settings(active_settings)

    dataset = load_dataset(active_config.questions_path)
    questions: List[Dict[str, Any]] = list(dataset["questions"])
    if active_config.max_questions is not None:
        questions = questions[: active_config.max_questions]

    chunks, corpus_registry = ingest_sample_corpus(
        active_config.sample_documents_dir,
        active_settings,
    )
    doc_file_types = {doc_id: rec.file_type for doc_id, rec in corpus_registry.items()}

    embedder, llm_service, embedding_mode, llm_mode = _resolve_providers(
        settings=active_settings,
        config=active_config,
        injected_embedder=injected_embedder,
        injected_llm=injected_llm,
    )

    chunk_embeddings = embedder.embed_texts([c.text for c in chunks])
    emb_dim = len(chunk_embeddings[0]) if chunk_embeddings else 0
    collection_name = (
        f"{active_config.chroma_collection_name}_d{emb_dim}"
        if emb_dim > 0
        else active_config.chroma_collection_name
    )

    vector_store = injected_vector_store or ChromaVectorStore(
        persist_directory=active_config.chroma_persist_dir,
        collection_name=collection_name,
    )
    # Reset previous eval vectors for this eval user to keep runs isolated & reproducible
    vector_store.delete_user_vectors(EVAL_USER_ID)
    vector_store.add_chunks(chunks=chunks, embeddings=chunk_embeddings)

    judge_evaluator: Optional[LLMJudgeEvaluator] = None
    if active_config.use_llm_judge:
        resolved_judge_llm = judge_llm or llm_service
        if resolved_judge_llm is not None:
            judge_evaluator = LLMJudgeEvaluator(
                llm_service=resolved_judge_llm,
                pricing_table=active_config.pricing_table,
            )

    question_rows: List[Dict[str, Any]] = []
    failed_questions: List[Dict[str, Any]] = []
    skipped_llm_count = 0

    for item in questions:
        qid = item["question_id"]
        qtext = item["question"]
        relevant_ids: List[str] = list(item.get("relevant_chunk_ids") or [])
        expected_docs: List[str] = list(item.get("expected_documents") or [])
        expected_page: Optional[int] = item.get("expected_page_number")
        expected_facts: List[str] = list(item.get("expected_facts") or [])
        expected_answer: str = item.get("expected_answer", "")
        unanswerable: bool = bool(item.get("unanswerable", False))

        total_t0 = time.perf_counter()
        query_embed_ms: Optional[float] = None
        retrieval_ms: Optional[float] = None
        generation_ms: Optional[float] = None

        retrieved_matches: List[VectorSearchMatch] = []
        answer_text: Optional[str] = None
        citations: List[SourceCitation] = []
        has_sufficient_context = False
        model_used: Optional[str] = None
        in_tokens: Optional[int] = None
        out_tokens: Optional[int] = None
        tot_tokens: Optional[int] = None
        est_cost: Optional[float] = None
        usage_classification = "not_executed"
        error_msg: Optional[str] = None

        try:
            t0 = time.perf_counter()
            q_vec = embedder.embed_query(qtext)
            query_embed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

            t1 = time.perf_counter()
            raw_matches = vector_store.search_similar(
                query_embedding=q_vec,
                user_id=EVAL_USER_ID,
                top_k=active_config.top_k,
            )
            retrieved_matches = [
                m
                for m in raw_matches
                if active_config.similarity_threshold is None
                or m.similarity >= active_config.similarity_threshold
            ]
            retrieval_ms = round((time.perf_counter() - t1) * 1000.0, 3)
        except Exception as exc:
            error_msg = f"Retrieval stage error: {exc}"

        retrieved_ids = [m.chunk_id for m in retrieved_matches]
        r1 = recall_at_k(retrieved_ids, relevant_ids, 1)
        r3 = recall_at_k(retrieved_ids, relevant_ids, 3)
        r5 = recall_at_k(retrieved_ids, relevant_ids, 5)
        pk = precision_at_k(retrieved_ids, relevant_ids, active_config.top_k)
        rr = reciprocal_rank(retrieved_ids, relevant_ids)
        ctx_rel = compute_context_relevance(
            question=qtext,
            retrieved_texts=[m.text for m in retrieved_matches],
            retrieved_chunk_ids=retrieved_ids,
            relevant_chunk_ids=relevant_ids,
            expected_facts=expected_facts,
        )

        if error_msg is None:
            built = build_context(
                matches=retrieved_matches,
                max_context_tokens=active_settings.max_context_tokens,
                document_file_types=doc_file_types,
            )
            if not built.included_matches:
                answer_text = INSUFFICIENT_CONTEXT_ANSWER
                citations = []
                has_sufficient_context = False
                usage_classification = "empty_retrieval_guard_no_llm_call"
            elif llm_service is None:
                skipped_llm_count += 1
                usage_classification = "not_run_no_llm"
            else:
                prompt = build_rag_prompt(
                    question=qtext,
                    context_text=built.context_text,
                )
                try:
                    t2 = time.perf_counter()
                    gen = llm_service.generate_answer(
                        system_instructions=prompt.system_instructions,
                        user_input=prompt.user_input,
                    )
                    generation_ms = round((time.perf_counter() - t2) * 1000.0, 3)
                    formatted = format_citations(
                        matches=built.included_matches,
                        document_file_types=doc_file_types,
                    )
                    answer_text, has_sufficient_context = validate_rag_answer(
                        answer=gen.answer,
                        retrieved_matches=built.included_matches,
                        citations=formatted,
                    )
                    citations = formatted if has_sufficient_context else []
                    model_used = gen.model
                    in_tokens = gen.input_tokens
                    out_tokens = gen.output_tokens
                    tot_tokens = gen.total_tokens
                    est_cost, usage_classification = estimate_generation_cost(
                        model=gen.model,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        pricing_table=active_config.pricing_table,
                    )
                except Exception as exc:
                    error_msg = f"Generation stage error: {exc}"

        total_ms = round((time.perf_counter() - total_t0) * 1000.0, 3)

        # Evaluate answer & citations only when generation actually produced an answer
        if answer_text is not None:
            ans_eval = evaluate_answer_deterministic(
                question=qtext,
                answer=answer_text,
                expected_answer=expected_answer,
                expected_facts=expected_facts,
                retrieved_texts=[m.text for m in retrieved_matches],
                unanswerable=unanswerable,
            )
            if judge_evaluator is not None and not unanswerable:
                ans_eval = judge_evaluator.judge(
                    question=qtext,
                    answer=answer_text,
                    retrieved_texts=[m.text for m in retrieved_matches],
                    baseline=ans_eval,
                )
            cite_eval = evaluate_citations(
                citations=citations,
                retrieved_matches=retrieved_matches,
                corpus_registry=corpus_registry,
                expected_documents=expected_docs,
                expected_page_number=expected_page,
                unanswerable=unanswerable,
                has_sufficient_context=has_sufficient_context,
            )
        else:
            ans_eval = AnswerEvaluationResult(
                evaluation_method="not_run",
                faithfulness=None,
                answer_relevance=None,
                context_utilization=None,
                refusal_correct=None,
                notes=llm_mode,
            )
            cite_eval = None

        row = {
            "question_id": qid,
            "category": item.get("category", "unknown"),
            "difficulty": item.get("difficulty", "unknown"),
            "unanswerable": unanswerable,
            "question": qtext,
            "expected_documents": expected_docs,
            "expected_page_number": expected_page,
            "relevant_chunk_ids": relevant_ids,
            "retrieved_chunk_ids": retrieved_ids,
            "recall_at_1": r1,
            "recall_at_3": r3,
            "recall_at_5": r5,
            "precision_at_k": pk,
            "reciprocal_rank": rr,
            "context_relevance": ctx_rel,
            "retrieval_hit": (r5 is not None and r5 > 0.0) if not unanswerable else True,
            "answer_executed": answer_text is not None,
            "answer_method": ans_eval.evaluation_method,
            "faithfulness": ans_eval.faithfulness,
            "answer_relevance": ans_eval.answer_relevance,
            "context_utilization": ans_eval.context_utilization,
            "refusal_correct": ans_eval.refusal_correct,
            "citation_count": cite_eval.citation_count if cite_eval else None,
            "citation_structural_accuracy": cite_eval.structural_accuracy if cite_eval else None,
            "citation_ground_truth_doc_hit": cite_eval.ground_truth_document_hit if cite_eval else None,
            "citation_ground_truth_page_hit": cite_eval.ground_truth_page_hit if cite_eval else None,
            "citation_all_passed": cite_eval.all_checks_passed if cite_eval else None,
            "citation_failures": cite_eval.failures if cite_eval else [],
            "query_embedding_ms": query_embed_ms,
            "vector_retrieval_ms": retrieval_ms,
            "llm_generation_ms": generation_ms,
            "total_response_ms": total_ms,
            "model": model_used,
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "total_tokens": tot_tokens,
            "estimated_cost_usd": est_cost,
            "usage_classification": usage_classification,
            "judge_model": ans_eval.judge_model,
            "judge_estimated_cost_usd": ans_eval.judge_estimated_cost_usd,
            "generated_answer": answer_text,
            "error": error_msg,
        }
        question_rows.append(row)
        if error_msg is not None:
            failed_questions.append({"question_id": qid, "error": error_msg})

    # Clean up evaluation vectors after completion if using temporary or standard store
    vector_store.delete_user_vectors(EVAL_USER_ID)

    answerable_rows = [r for r in question_rows if not r["unanswerable"]]
    executed_answer_rows = [r for r in question_rows if r["answer_executed"]]

    retrieval_metrics = {
        "measurement_type": "measured_from_vector_store",
        "embedding_provider_mode": embedding_mode,
        "top_k": active_config.top_k,
        "similarity_threshold": active_config.similarity_threshold,
        "answerable_questions": len(answerable_rows),
        "unanswerable_questions": len(question_rows) - len(answerable_rows),
        "retrieval_success_rate_at_k": safe_mean(
            [1.0 if (r["recall_at_5"] or 0.0) > 0 else 0.0 for r in answerable_rows]
        ),
        "recall_at_1": safe_mean([r["recall_at_1"] for r in answerable_rows]),
        "recall_at_3": safe_mean([r["recall_at_3"] for r in answerable_rows]),
        "recall_at_5": safe_mean([r["recall_at_5"] for r in answerable_rows]),
        "precision_at_k": safe_mean([r["precision_at_k"] for r in answerable_rows]),
        "mrr": mean_reciprocal_rank(
            [(r["retrieved_chunk_ids"], r["relevant_chunk_ids"]) for r in answerable_rows]
        ),
        "context_relevance": safe_mean([r["context_relevance"] for r in question_rows]),
    }

    answer_metrics = {
        "llm_execution_status": llm_mode,
        "questions_with_evaluated_answers": len(executed_answer_rows),
        "questions_skipped_no_llm": skipped_llm_count,
        "faithfulness": safe_mean([r["faithfulness"] for r in executed_answer_rows]),
        "answer_relevance": safe_mean([r["answer_relevance"] for r in executed_answer_rows]),
        "context_utilization": safe_mean([r["context_utilization"] for r in executed_answer_rows]),
        "unanswerable_refusal_accuracy": safe_mean(
            [
                1.0 if r["refusal_correct"] else 0.0
                for r in executed_answer_rows
                if r["unanswerable"] and r["refusal_correct"] is not None
            ]
        ),
        "notes": (
            "LLM generation did not run; answer quality metrics are marked None (NOT RUN)."
            if not executed_answer_rows
            else "Deterministic claim/fact grounding (plus optional LLM judge when enabled)."
        ),
    }

    cited_rows = [r for r in executed_answer_rows if r["citation_all_passed"] is not None]
    citation_metrics = {
        "evaluated_questions": len(cited_rows),
        "citation_structural_accuracy": safe_mean(
            [r["citation_structural_accuracy"] for r in cited_rows]
        ),
        "citation_all_checks_pass_rate": safe_mean(
            [1.0 if r["citation_all_passed"] else 0.0 for r in cited_rows]
        ),
        "ground_truth_document_hit_rate": safe_mean(
            [
                1.0 if r["citation_ground_truth_doc_hit"] else 0.0
                for r in cited_rows
                if r["citation_ground_truth_doc_hit"] is not None
            ]
        ),
        "ground_truth_pdf_page_hit_rate": safe_mean(
            [
                1.0 if r["citation_ground_truth_page_hit"] else 0.0
                for r in cited_rows
                if r["citation_ground_truth_page_hit"] is not None
            ]
        ),
    }

    total_in_tokens = sum(r["input_tokens"] or 0 for r in question_rows if r["input_tokens"] is not None)
    total_out_tokens = sum(r["output_tokens"] or 0 for r in question_rows if r["output_tokens"] is not None)
    total_all_tokens = sum(r["total_tokens"] or 0 for r in question_rows if r["total_tokens"] is not None)
    has_provider_usage = any(r["total_tokens"] is not None for r in question_rows)
    total_est_cost = round(
        sum(r["estimated_cost_usd"] or 0.0 for r in question_rows if r["estimated_cost_usd"] is not None),
        8,
    ) if has_provider_usage else None

    performance_metrics = {
        "average_query_embedding_ms": safe_mean([r["query_embedding_ms"] for r in question_rows]),
        "average_vector_retrieval_ms": safe_mean([r["vector_retrieval_ms"] for r in question_rows]),
        "average_llm_generation_ms": safe_mean([r["llm_generation_ms"] for r in question_rows]),
        "average_total_response_ms": safe_mean([r["total_response_ms"] for r in question_rows]),
        "p95_total_response_ms": percentile([r["total_response_ms"] for r in question_rows], 95.0),
        "token_usage_status": "provider_reported" if has_provider_usage else "missing_or_not_run",
        "total_input_tokens": total_in_tokens if has_provider_usage else None,
        "total_output_tokens": total_out_tokens if has_provider_usage else None,
        "total_tokens": total_all_tokens if has_provider_usage else None,
        "cost_status": "estimated_from_configured_pricing" if total_est_cost is not None else "not_available",
        "total_estimated_cost_usd": total_est_cost,
        "pricing_table_usd_per_1m": {k: asdict(v) for k, v in active_config.pricing_table.items()},
    }

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_name": dataset.get("dataset_name"),
        "dataset_size": len(dataset["questions"]),
        "questions_executed": len(question_rows),
        "corpus_document_count": len(corpus_registry),
        "corpus_chunk_count": len(chunks),
        "evaluation_configuration": {
            "mode_requested": active_config.mode,
            "embedding_mode_actual": embedding_mode,
            "llm_mode_actual": llm_mode,
            "top_k": active_config.top_k,
            "similarity_threshold": active_config.similarity_threshold,
            "use_llm_judge": active_config.use_llm_judge,
            "judge_model": active_config.judge_model if active_config.use_llm_judge else None,
            "chunk_size_tokens": active_settings.chunk_size_tokens,
            "chunk_overlap_tokens": active_settings.chunk_overlap_tokens,
        },
        "retrieval": retrieval_metrics,
        "answer_quality": answer_metrics,
        "citations": citation_metrics,
        "performance": performance_metrics,
        "failed_questions": failed_questions,
        "skipped_tests_or_stages": (
            ["llm_answer_generation", "citation_verification_on_llm_answers"]
            if llm_service is None
            else []
        ),
    }

    results_dir = active_config.results_dir
    results_dir.mkdir(parents=True, exist_ok=True)
    _write_json(results_dir / "evaluation_summary.json", summary)
    _write_json(results_dir / "retrieval_metrics.json", retrieval_metrics)
    _write_json(results_dir / "answer_metrics.json", answer_metrics)
    _write_json(results_dir / "citation_metrics.json", citation_metrics)
    _write_json(results_dir / "performance_metrics.json", performance_metrics)
    _write_csv(results_dir / "evaluation_results.csv", question_rows)

    return summary


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            serialized = {
                k: json.dumps(v) if isinstance(v, (list, dict)) else v
                for k, v in row.items()
            }
            writer.writerow(serialized)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run IntelliDocs AI Phase 8 RAG evaluation.")
    parser.add_argument(
        "--mode",
        choices=["auto", "live", "deterministic"],
        default="auto",
        help="Evaluation execution mode (default: auto).",
    )
    parser.add_argument("--top-k", type=int, default=None, help="Top K retrieval count (1-50).")
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=None,
        help="Optional cosine similarity threshold (0.0-1.0).",
    )
    parser.add_argument(
        "--max-questions",
        type=int,
        default=None,
        help="Optional cap on number of dataset questions to execute.",
    )
    parser.add_argument(
        "--use-llm-judge",
        action="store_true",
        help="Enable optional separate LLM-as-judge scoring alongside deterministic metrics.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    settings = get_settings()
    cfg = EvaluationConfig.from_settings(
        settings=settings,
        top_k=args.top_k,
        similarity_threshold=args.similarity_threshold,
        max_questions=args.max_questions,
        mode=args.mode,
        use_llm_judge=args.use_llm_judge,
    )
    summary = run_evaluation(config=cfg, settings=settings)
    print(json.dumps(summary, indent=2))
    return 0 if not summary["failed_questions"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
