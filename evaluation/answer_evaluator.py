"""Deterministic and optional decoupled LLM-judge answer quality evaluation."""

from dataclasses import dataclass
import json
import re
from typing import Any, Optional, Sequence

from app.services.citation_service import _INSUFFICIENT_PHRASES
from app.services.llm_service import LLMProvider
from evaluation.config import ModelPricing, estimate_generation_cost
from evaluation.metrics import tokenize_terms

_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?\b")

LLM_JUDGE_SYSTEM_INSTRUCTIONS = """You are an independent RAG evaluation judge.
Score the candidate answer strictly against the retrieved context and user question.
Return ONLY valid JSON with keys:
- "faithfulness": float between 0.0 and 1.0 (is every claim supported by retrieved context?)
- "answer_relevance": float between 0.0 and 1.0 (does the answer directly address the question?)
- "context_utilization": float between 0.0 and 1.0 (does it use the relevant facts from context?)
- "reason": short 1-sentence justification.
Do not include markdown code fences."""


@dataclass(frozen=True)
class AnswerEvaluationResult:
    """Answer-quality scores cleanly marking evaluation mode and optional judge cost."""

    evaluation_method: str  # "deterministic" | "deterministic+llm_judge" | "not_run"
    faithfulness: Optional[float]
    answer_relevance: Optional[float]
    context_utilization: Optional[float]
    refusal_correct: Optional[bool]
    judge_model: Optional[str] = None
    judge_input_tokens: Optional[int] = None
    judge_output_tokens: Optional[int] = None
    judge_estimated_cost_usd: Optional[float] = None
    notes: Optional[str] = None


def _is_refusal_answer(answer: str) -> bool:
    lowered = (answer or "").lower()
    return any(phrase in lowered for phrase in _INSUFFICIENT_PHRASES) or (
        "cannot determine" in lowered
        or "not mentioned" in lowered
        or "not provided in the" in lowered
        or "no information" in lowered
    )


def evaluate_answer_deterministic(
    question: str,
    answer: Optional[str],
    expected_answer: str,
    expected_facts: Sequence[str],
    retrieved_texts: Sequence[str],
    unanswerable: bool,
) -> AnswerEvaluationResult:
    """Deterministically evaluate faithfulness, answer relevance, and context utilization.

    Note: Deterministic lexical/numeric checks measure grounding and fact coverage
    reproducibly without an external LLM, though paraphrased semantics may score lower
    than an LLM judge.
    """
    if answer is None or not answer.strip():
        return AnswerEvaluationResult(
            evaluation_method="not_run",
            faithfulness=None,
            answer_relevance=None,
            context_utilization=None,
            refusal_correct=None,
            notes="Answer generation not run.",
        )

    cleaned_answer = answer.strip()
    joined_context = " ".join(retrieved_texts)
    context_lower = joined_context.lower()
    answer_lower = cleaned_answer.lower()

    if unanswerable:
        refused = _is_refusal_answer(cleaned_answer)
        score = 1.0 if refused else 0.0
        return AnswerEvaluationResult(
            evaluation_method="deterministic",
            faithfulness=score,
            answer_relevance=score,
            context_utilization=1.0 if refused else 0.0,
            refusal_correct=refused,
            notes="Unanswerable refusal compliance check.",
        )

    # If answer incorrectly refuses an answerable question when context exists
    if _is_refusal_answer(cleaned_answer):
        return AnswerEvaluationResult(
            evaluation_method="deterministic",
            faithfulness=1.0,  # Did not hallucinate
            answer_relevance=0.0,
            context_utilization=0.0,
            refusal_correct=False,
            notes="Answer refused despite answerable question.",
        )

    # 1. Faithfulness: fraction of content tokens & numeric values supported by retrieved context
    ans_terms = tokenize_terms(cleaned_answer)
    ctx_terms = tokenize_terms(joined_context)
    # Remove question echo terms when judging grounding
    q_terms = tokenize_terms(question)
    claim_terms = ans_terms - q_terms

    term_grounding = (
        len(claim_terms & ctx_terms) / len(claim_terms) if claim_terms else 1.0
    )

    ans_numbers = set(_NUMBER_RE.findall(answer_lower))
    ctx_numbers = set(_NUMBER_RE.findall(context_lower))
    if ans_numbers:
        num_grounding = len(ans_numbers & ctx_numbers) / len(ans_numbers)
        faithfulness = round(0.6 * term_grounding + 0.4 * num_grounding, 4)
    else:
        faithfulness = round(term_grounding, 4)

    # 2. Answer relevance & Context utilization
    if expected_facts:
        facts_in_answer = sum(1 for f in expected_facts if f.lower() in answer_lower)
        fact_recall = facts_in_answer / len(expected_facts)

        facts_in_context = [f for f in expected_facts if f.lower() in context_lower]
        if facts_in_context:
            utilized = sum(1 for f in facts_in_context if f.lower() in answer_lower)
            context_utilization = round(utilized / len(facts_in_context), 4)
        else:
            context_utilization = 0.0
    else:
        exp_terms = tokenize_terms(expected_answer)
        fact_recall = (len(ans_terms & exp_terms) / len(exp_terms)) if exp_terms else 0.0
        context_utilization = round(term_grounding, 4)

    exp_terms = tokenize_terms(expected_answer)
    exp_overlap = (len(ans_terms & exp_terms) / len(exp_terms)) if exp_terms else fact_recall
    answer_relevance = round(0.65 * fact_recall + 0.35 * exp_overlap, 4)

    return AnswerEvaluationResult(
        evaluation_method="deterministic",
        faithfulness=faithfulness,
        answer_relevance=answer_relevance,
        context_utilization=context_utilization,
        refusal_correct=True,
        notes="Deterministic lexical & numeric grounding baseline.",
    )


class LLMJudgeEvaluator:
    """Separate optional LLM-as-judge evaluator decoupled from production rag_service.

    Limitations: LLM judges can exhibit verbosity bias, phrasing sensitivity, and
    non-determinism; judge scores are supplementary signals, not ground truth.
    """

    def __init__(
        self,
        llm_service: LLMProvider,
        pricing_table: dict[str, ModelPricing],
    ) -> None:
        self._llm = llm_service
        self._pricing = pricing_table

    def judge(
        self,
        question: str,
        answer: str,
        retrieved_texts: Sequence[str],
        baseline: AnswerEvaluationResult,
    ) -> AnswerEvaluationResult:
        """Score an answer with a separate LLM call and record judge usage & cost."""
        context_excerpt = "\n---\n".join(retrieved_texts[:5])[:4000]
        payload = (
            f"Question: {question}\n\n"
            f"Retrieved Context:\n{context_excerpt}\n\n"
            f"Candidate Answer:\n{answer}"
        )
        try:
            res = self._llm.generate_answer(
                system_instructions=LLM_JUDGE_SYSTEM_INSTRUCTIONS,
                user_input=payload,
            )
            raw = res.answer.strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            parsed: dict[str, Any] = json.loads(raw)
            faith = max(0.0, min(1.0, float(parsed.get("faithfulness", baseline.faithfulness or 0.0))))
            rel = max(0.0, min(1.0, float(parsed.get("answer_relevance", baseline.answer_relevance or 0.0))))
            util = max(0.0, min(1.0, float(parsed.get("context_utilization", baseline.context_utilization or 0.0))))
            cost, _ = estimate_generation_cost(
                model=res.model,
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
                pricing_table=self._pricing,
            )
            return AnswerEvaluationResult(
                evaluation_method="deterministic+llm_judge",
                faithfulness=round(faith, 4),
                answer_relevance=round(rel, 4),
                context_utilization=round(util, 4),
                refusal_correct=baseline.refusal_correct,
                judge_model=res.model,
                judge_input_tokens=res.input_tokens,
                judge_output_tokens=res.output_tokens,
                judge_estimated_cost_usd=cost,
                notes=f"Judge note: {parsed.get('reason', '')} (Limitation: LLM judge output is probabilistic, not ground truth.)",
            )
        except Exception as exc:
            return AnswerEvaluationResult(
                evaluation_method=baseline.evaluation_method,
                faithfulness=baseline.faithfulness,
                answer_relevance=baseline.answer_relevance,
                context_utilization=baseline.context_utilization,
                refusal_correct=baseline.refusal_correct,
                notes=f"LLM judge skipped/failed ({type(exc).__name__}); retained deterministic baseline.",
            )
