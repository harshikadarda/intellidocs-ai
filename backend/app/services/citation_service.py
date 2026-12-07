"""Source citation formatting and RAG answer validation utilities."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence
import uuid

from app.services.vector_store import VectorSearchMatch

INSUFFICIENT_CONTEXT_ANSWER = (
    "The uploaded documents do not contain sufficient information to answer this question."
)

_INSUFFICIENT_PHRASES = (
    "do not contain sufficient information",
    "does not contain sufficient information",
    "not contain enough information",
    "no relevant document context",
    "cannot answer from the provided",
)


@dataclass(frozen=True)
class SourceCitation:
    """Grounded source citation pointing strictly to an actual retrieved chunk."""

    document_id: uuid.UUID
    filename: str
    page_number: Optional[int]
    chunk_id: str
    relevant_excerpt: str


def _build_excerpt(text: str, max_chars: int = 320) -> str:
    """Create a clean excerpt directly from retrieved chunk text."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    cutoff = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
    return f"{cutoff or cleaned[:max_chars]}..."


def format_citations(
    matches: Sequence[VectorSearchMatch],
    document_file_types: Optional[Dict[uuid.UUID, str]] = None,
    max_excerpt_chars: int = 320,
) -> List[SourceCitation]:
    """Convert retrieved chunks into deduplicated, non-fabricated source citations.

    For TXT documents without meaningful page pagination, ``page_number`` is
    represented as ``None`` (JSON ``null``) instead of inventing a page number.
    """
    citations: List[SourceCitation] = []
    seen_chunk_ids: set[str] = set()

    for match in matches:
        if match.chunk_id in seen_chunk_ids:
            continue
        seen_chunk_ids.add(match.chunk_id)

        file_type = (
            document_file_types.get(match.document_id)
            if document_file_types
            else ("txt" if match.filename.lower().endswith(".txt") else "pdf")
        )
        page_num: Optional[int] = None if file_type == "txt" else int(match.page_number)

        citations.append(
            SourceCitation(
                document_id=match.document_id,
                filename=match.filename,
                page_number=page_num,
                chunk_id=match.chunk_id,
                relevant_excerpt=_build_excerpt(match.text, max_chars=max_excerpt_chars),
            )
        )

    return citations


def validate_rag_answer(
    answer: str,
    retrieved_matches: Sequence[VectorSearchMatch],
    citations: Sequence[SourceCitation],
) -> tuple[str, bool]:
    """Validate that an LLM answer is non-empty, safe, and citation-consistent.

    Returns ``(cleaned_answer, has_sufficient_context)``.
    Note: automated checks validate structural grounding and absence of fabricated
    citations, not external factual truth.
    """
    cleaned = answer.strip() if isinstance(answer, str) else ""
    if not cleaned:
        raise ValueError("Generated answer must not be empty.")

    retrieved_ids = {match.chunk_id for match in retrieved_matches}
    for citation in citations:
        if citation.chunk_id not in retrieved_ids:
            raise ValueError(
                f"Citation '{citation.chunk_id}' does not match any retrieved chunk."
            )

    if not retrieved_matches:
        return INSUFFICIENT_CONTEXT_ANSWER, False

    lowered = cleaned.lower()
    if any(phrase in lowered for phrase in _INSUFFICIENT_PHRASES):
        return cleaned, False

    return cleaned, True
