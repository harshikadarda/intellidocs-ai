"""Unit tests for Phase 8 retrieval metrics, citation checks, answer eval, and runner."""

from pathlib import Path
import sys
import uuid

import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.config import Settings  # noqa: E402
from app.services.citation_service import INSUFFICIENT_CONTEXT_ANSWER, SourceCitation  # noqa: E402
from app.services.llm_service import LLMGenerationResult  # noqa: E402
from app.services.vector_store import VectorSearchMatch  # noqa: E402
from evaluation.answer_evaluator import (  # noqa: E402
    LLMJudgeEvaluator,
    evaluate_answer_deterministic,
)
from evaluation.citation_evaluator import DocumentCorpusRecord, evaluate_citations  # noqa: E402
from evaluation.config import DEFAULT_MODEL_PRICING, EvaluationConfig, estimate_generation_cost  # noqa: E402
from evaluation.evaluate import load_dataset, run_evaluation  # noqa: E402
from evaluation.metrics import (  # noqa: E402
    compute_context_relevance,
    mean_reciprocal_rank,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)


def test_retrieval_metrics_known_examples() -> None:
    """Recall@K, Precision@K, MRR, and context relevance match known calculations."""
    retrieved = ["c3", "c1", "c4", "c2", "c5"]
    relevant = ["c1", "c2"]

    assert recall_at_k(retrieved, relevant, 1) == 0.0
    assert recall_at_k(retrieved, relevant, 3) == 0.5
    assert recall_at_k(retrieved, relevant, 5) == 1.0
    assert recall_at_k(retrieved, [], 5) is None

    assert precision_at_k(retrieved, relevant, 1) == 0.0
    assert precision_at_k(retrieved, relevant, 4) == 0.5
    assert precision_at_k([], relevant, 5) == 0.0

    assert reciprocal_rank(retrieved, relevant) == 0.5  # first relevant ("c1") at rank 2
    assert reciprocal_rank(["c9", "c8"], relevant) == 0.0

    mrr = mean_reciprocal_rank(
        [
            (["c1", "c2"], ["c1"]),        # RR = 1.0
            (["c9", "c1", "c2"], ["c1"]),  # RR = 0.5
            (["c8"], []),                  # unanswerable -> ignored
        ]
    )
    assert mrr == 0.75

    ctx_rel = compute_context_relevance(
        question="What is the probation period?",
        retrieved_texts=["Full-time hires complete a 90-day probationary period."],
        retrieved_chunk_ids=["c1"],
        relevant_chunk_ids=["c1"],
        expected_facts=["90-day"],
    )
    assert ctx_rel == 1.0
    assert percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0


def test_citation_evaluator_rejects_fabricated_or_mismatched_metadata() -> None:
    """Citation verification never passes on format alone when metadata or excerpt mismatches."""
    doc_pdf = uuid.uuid4()
    doc_txt = uuid.uuid4()
    user_id = uuid.uuid4()

    registry = {
        doc_pdf: DocumentCorpusRecord(doc_pdf, "report.pdf", "pdf"),
        doc_txt: DocumentCorpusRecord(doc_txt, "notes.txt", "txt"),
    }
    matches = [
        VectorSearchMatch(
            chunk_id=f"{doc_pdf}:p2:c0",
            document_id=doc_pdf,
            user_id=user_id,
            filename="report.pdf",
            page_number=2,
            chunk_index=0,
            text="Median latency across Q3 queries was 1,180 ms.",
            distance=0.1,
            similarity=0.9,
        ),
        VectorSearchMatch(
            chunk_id=f"{doc_txt}:p1:c0",
            document_id=doc_txt,
            user_id=user_id,
            filename="notes.txt",
            page_number=1,
            chunk_index=0,
            text="Default access token lifetime is 30 minutes.",
            distance=0.2,
            similarity=0.8,
        ),
    ]

    valid_pdf_cite = SourceCitation(
        document_id=doc_pdf,
        filename="report.pdf",
        page_number=2,
        chunk_id=f"{doc_pdf}:p2:c0",
        relevant_excerpt="Median latency across Q3 queries was 1,180 ms.",
    )
    res_ok = evaluate_citations(
        citations=[valid_pdf_cite],
        retrieved_matches=matches,
        corpus_registry=registry,
        expected_documents=["report.pdf"],
        expected_page_number=2,
        unanswerable=False,
        has_sufficient_context=True,
    )
    assert res_ok.all_checks_passed is True
    assert res_ok.structural_accuracy == 1.0

    # Bad citations: wrong PDF page, non-null TXT page, fabricated chunk_id, mismatched excerpt
    bad_cites = [
        SourceCitation(doc_pdf, "report.pdf", 99, f"{doc_pdf}:p2:c0", "Median latency across Q3"),
        SourceCitation(doc_txt, "notes.txt", 1, f"{doc_txt}:p1:c0", "Default access token lifetime"),
        SourceCitation(doc_pdf, "wrong_name.pdf", 2, f"{doc_pdf}:p9:c0", "Invented text not in chunk"),
    ]
    res_bad = evaluate_citations(
        citations=bad_cites,
        retrieved_matches=matches,
        corpus_registry=registry,
        expected_documents=["report.pdf"],
        expected_page_number=2,
        unanswerable=False,
        has_sufficient_context=True,
    )
    assert res_bad.all_checks_passed is False
    assert res_bad.invalid_citations == 3
    assert len(res_bad.failures) >= 4


def test_answer_evaluator_cost_estimation_and_decoupled_judge() -> None:
    """Deterministic evaluator detects numeric hallucinations and optional judge logs cost."""
    grounded = evaluate_answer_deterministic(
        question="What is the meal limit?",
        answer="Employees may claim up to USD 75 per day for meals.",
        expected_answer="Employees may claim up to USD 75 per day for meals.",
        expected_facts=["USD 75"],
        retrieved_texts=["Employees traveling on company business may claim up to USD 75 per day for meals."],
        unanswerable=False,
    )
    hallucinated = evaluate_answer_deterministic(
        question="What is the meal limit?",
        answer="Employees may claim up to USD 999 per day for meals.",
        expected_answer="Employees may claim up to USD 75 per day for meals.",
        expected_facts=["USD 75"],
        retrieved_texts=["Employees traveling on company business may claim up to USD 75 per day for meals."],
        unanswerable=False,
    )
    assert grounded.faithfulness is not None and hallucinated.faithfulness is not None
    assert grounded.faithfulness > hallucinated.faithfulness
    assert grounded.answer_relevance == 1.0

    refusal_ok = evaluate_answer_deterministic(
        question="What is the CEO salary?",
        answer=INSUFFICIENT_CONTEXT_ANSWER,
        expected_answer=INSUFFICIENT_CONTEXT_ANSWER,
        expected_facts=[],
        retrieved_texts=["Unrelated HR text"],
        unanswerable=True,
    )
    assert refusal_ok.refusal_correct is True
    assert refusal_ok.faithfulness == 1.0

    cost, status = estimate_generation_cost("gpt-4o-mini", 1000, 500, DEFAULT_MODEL_PRICING)
    assert status == "provider_reported_usage_estimated_cost"
    assert cost == pytest.approx(0.00045)

    missing_cost, missing_status = estimate_generation_cost("gpt-4o-mini", None, None, DEFAULT_MODEL_PRICING)
    assert missing_cost is None
    assert missing_status == "missing_usage_data"

    class _MockJudgeLLM:
        def generate_answer(self, system_instructions: str, user_input: str) -> LLMGenerationResult:
            return LLMGenerationResult(
                answer='{"faithfulness": 0.95, "answer_relevance": 0.9, "context_utilization": 0.92, "reason": "Supported."}',
                model="gpt-4o-mini",
                input_tokens=200,
                output_tokens=40,
                total_tokens=240,
            )

    judge = LLMJudgeEvaluator(_MockJudgeLLM(), DEFAULT_MODEL_PRICING)
    judged = judge.judge(
        question="What is the meal limit?",
        answer="Employees may claim up to USD 75 per day for meals.",
        retrieved_texts=["USD 75 per day for meals."],
        baseline=grounded,
    )
    assert judged.evaluation_method == "deterministic+llm_judge"
    assert judged.judge_model == "gpt-4o-mini"
    assert judged.judge_estimated_cost_usd is not None


def test_dataset_size_and_deterministic_eval_runner(tmp_path: Path) -> None:
    """Dataset has >= 50 questions and deterministic runner writes JSON/CSV without fake LLM output."""
    dataset = load_dataset(ROOT_DIR / "evaluation" / "questions.json")
    assert len(dataset["questions"]) >= 50

    settings = Settings(app_env="test")
    cfg = EvaluationConfig.from_settings(
        settings=settings,
        max_questions=5,
        mode="deterministic",
        results_dir=tmp_path / "results",
        chroma_persist_dir=tmp_path / "chroma",
    )
    summary = run_evaluation(config=cfg, settings=settings)

    assert summary["questions_executed"] == 5
    assert summary["answer_quality"]["questions_with_evaluated_answers"] == 0
    assert "NOT RUN" in summary["answer_quality"]["llm_execution_status"]
    assert summary["retrieval"]["recall_at_5"] is not None
    assert (tmp_path / "results" / "evaluation_summary.json").is_file()
    assert (tmp_path / "results" / "evaluation_results.csv").is_file()
