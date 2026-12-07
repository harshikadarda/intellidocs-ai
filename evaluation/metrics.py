"""Transparent Information Retrieval (IR) & latency aggregation metrics."""

import math
import re
from typing import Iterable, List, Optional, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_STOPWORDS = {
    "the", "and", "for", "are", "with", "that", "this", "from", "what", "when",
    "where", "which", "how", "does", "have", "has", "into", "than", "their",
    "they", "about", "many", "much", "per", "after", "before", "between",
}


def tokenize_terms(text: str) -> set[str]:
    """Extract normalized alphanumeric terms excluding common stop words."""
    tokens = _TOKEN_RE.findall((text or "").lower())
    return {tok for tok in tokens if len(tok) > 1 and tok not in _STOPWORDS}


def recall_at_k(
    retrieved_chunk_ids: Sequence[str],
    relevant_chunk_ids: Sequence[str],
    k: int,
) -> Optional[float]:
    """Fraction of ground-truth relevant chunks found inside the top-K retrieved results.

    Returns ``None`` when ``relevant_chunk_ids`` is empty (e.g., unanswerable queries
    that have no ground-truth target chunk).
    """
    if k < 1:
        raise ValueError("k must be >= 1")
    relevant = set(relevant_chunk_ids)
    if not relevant:
        return None
    top_k = set(retrieved_chunk_ids[:k])
    hits = len(top_k.intersection(relevant))
    return hits / len(relevant)


def precision_at_k(
    retrieved_chunk_ids: Sequence[str],
    relevant_chunk_ids: Sequence[str],
    k: int,
) -> Optional[float]:
    """Proportion of top-K retrieved chunks that are relevant ground-truth chunks.

    Returns ``None`` when ``relevant_chunk_ids`` is empty (unanswerable questions).
    """
    if k < 1:
        raise ValueError("k must be >= 1")
    relevant = set(relevant_chunk_ids)
    if not relevant:
        return None
    top_k = list(retrieved_chunk_ids[:k])
    if not top_k:
        return 0.0
    hits = sum(1 for cid in top_k if cid in relevant)
    return hits / len(top_k)


def reciprocal_rank(
    retrieved_chunk_ids: Sequence[str],
    relevant_chunk_ids: Sequence[str],
) -> Optional[float]:
    """1 / rank (1-based) of the first relevant chunk, or 0.0 if none found."""
    relevant = set(relevant_chunk_ids)
    if not relevant:
        return None
    for idx, cid in enumerate(retrieved_chunk_ids, start=1):
        if cid in relevant:
            return 1.0 / idx
    return 0.0


def mean_reciprocal_rank(
    pairs: Iterable[tuple[Sequence[str], Sequence[str]]],
) -> Optional[float]:
    """Compute Mean Reciprocal Rank across all answerable queries."""
    scores: List[float] = []
    for retrieved_ids, relevant_ids in pairs:
        rr = reciprocal_rank(retrieved_ids, relevant_ids)
        if rr is not None:
            scores.append(rr)
    return safe_mean(scores)


def compute_context_relevance(
    question: str,
    retrieved_texts: Sequence[str],
    retrieved_chunk_ids: Sequence[str],
    relevant_chunk_ids: Sequence[str],
    expected_facts: Sequence[str] = (),
) -> float:
    """Measure how relevant retrieved chunks are to the question & ground truth.

    For answerable queries: combines relevant chunk ratio inside retrieved results
    with expected-fact coverage inside retrieved context (0.0 .. 1.0).
    For unanswerable queries (no ``relevant_chunk_ids``): returns ``1.0`` when no
    spurious chunks passed threshold or measures lexical restraint against false hits.
    """
    relevant = set(relevant_chunk_ids)
    joined = " ".join(retrieved_texts).lower()

    if not relevant:
        return 1.0 if not retrieved_texts else 0.0

    if not retrieved_chunk_ids:
        return 0.0

    chunk_precision = sum(1 for cid in retrieved_chunk_ids if cid in relevant) / len(retrieved_chunk_ids)
    if expected_facts:
        fact_hits = sum(1 for fact in expected_facts if fact.lower() in joined)
        fact_coverage = fact_hits / len(expected_facts)
    else:
        q_terms = tokenize_terms(question)
        c_terms = tokenize_terms(joined)
        fact_coverage = (len(q_terms & c_terms) / len(q_terms)) if q_terms else 0.0

    return round(0.5 * chunk_precision + 0.5 * fact_coverage, 4)


def safe_mean(values: Sequence[Optional[float | int]]) -> Optional[float]:
    """Return rounded mean ignoring ``None`` values, or ``None`` if empty."""
    valid = [float(v) for v in values if v is not None]
    if not valid:
        return None
    return round(sum(valid) / len(valid), 4)


def percentile(values: Sequence[Optional[float | int]], pct: float) -> Optional[float]:
    """Compute linear-interpolated percentile (0..100) ignoring ``None`` values."""
    valid = sorted(float(v) for v in values if v is not None)
    if not valid:
        return None
    if len(valid) == 1:
        return round(valid[0], 4)
    rank = (pct / 100.0) * (len(valid) - 1)
    low = int(math.floor(rank))
    high = int(math.ceil(rank))
    if low == high:
        return round(valid[low], 4)
    frac = rank - low
    return round(valid[low] + (valid[high] - valid[low]) * frac, 4)
