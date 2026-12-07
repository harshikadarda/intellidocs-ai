"""Strict citation accuracy and provenance verification."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence
import uuid

from app.services.citation_service import SourceCitation
from app.services.vector_store import VectorSearchMatch


@dataclass(frozen=True)
class DocumentCorpusRecord:
    """Canonical ground-truth metadata for an ingested evaluation document."""

    document_id: uuid.UUID
    filename: str
    file_type: str  # "pdf" | "txt"


@dataclass(frozen=True)
class CitationEvaluationResult:
    """Detailed verification result for all citations returned by a RAG turn."""

    citation_count: int
    valid_citations: int
    invalid_citations: int
    structural_accuracy: float
    ground_truth_document_hit: Optional[bool]
    ground_truth_page_hit: Optional[bool]
    all_checks_passed: bool
    failures: List[str] = field(default_factory=list)


def _normalize_ws(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _excerpt_matches_chunk(excerpt: str, chunk_text: str) -> bool:
    """Confirm citation excerpt matches a real normalized substring of chunk text."""
    norm_chunk = _normalize_ws(chunk_text)
    norm_excerpt = _normalize_ws(excerpt)
    if not norm_excerpt:
        return False
    if norm_excerpt.endswith("..."):
        norm_excerpt = norm_excerpt[:-3].strip()
    if not norm_excerpt:
        return False
    return norm_excerpt in norm_chunk


def evaluate_citations(
    citations: Sequence[SourceCitation],
    retrieved_matches: Sequence[VectorSearchMatch],
    corpus_registry: Dict[uuid.UUID, DocumentCorpusRecord],
    expected_documents: Sequence[str],
    expected_page_number: Optional[int],
    unanswerable: bool,
    has_sufficient_context: bool,
) -> CitationEvaluationResult:
    """Verify every citation against actual retrieved chunks and corpus metadata.

    Never treats formatting alone as valid: checks document_id existence, filename
    equality, chunk_id presence inside retrieved results, page_number truth (None
    for TXT, exact 1-based page for PDF), and substring excerpt correspondence.
    """
    retrieved_by_chunk: Dict[str, VectorSearchMatch] = {
        m.chunk_id: m for m in retrieved_matches
    }
    failures: List[str] = []
    valid_count = 0
    invalid_count = 0

    for idx, cite in enumerate(citations, start=1):
        cite_errors: List[str] = []

        # 1. Document exists in registry
        doc_rec = corpus_registry.get(cite.document_id)
        if doc_rec is None:
            cite_errors.append(
                f"Citation[{idx}] document_id={cite.document_id} does not exist in corpus."
            )
        else:
            # 2. Filename matches canonical metadata
            if cite.filename != doc_rec.filename:
                cite_errors.append(
                    f"Citation[{idx}] filename='{cite.filename}' != expected '{doc_rec.filename}'."
                )

        # 3. chunk_id must belong to retrieved results
        match = retrieved_by_chunk.get(cite.chunk_id)
        if match is None:
            cite_errors.append(
                f"Citation[{idx}] chunk_id='{cite.chunk_id}' was not in retrieved results."
            )
        else:
            if match.document_id != cite.document_id:
                cite_errors.append(
                    f"Citation[{idx}] chunk document_id mismatch ({cite.document_id} vs {match.document_id})."
                )
            # 4. Page number matches metadata convention
            if doc_rec is not None:
                if doc_rec.file_type == "txt" and cite.page_number is not None:
                    cite_errors.append(
                        f"Citation[{idx}] TXT citation must have page_number=None, got {cite.page_number}."
                    )
                elif doc_rec.file_type == "pdf" and cite.page_number != match.page_number:
                    cite_errors.append(
                        f"Citation[{idx}] PDF page_number={cite.page_number} != chunk page {match.page_number}."
                    )
            # 5. Excerpt must come from actual chunk text
            if not _excerpt_matches_chunk(cite.relevant_excerpt, match.text):
                cite_errors.append(
                    f"Citation[{idx}] excerpt does not match chunk text for '{cite.chunk_id}'."
                )

        if cite_errors:
            invalid_count += 1
            failures.extend(cite_errors)
        else:
            valid_count += 1

    total = len(citations)
    structural_accuracy = (valid_count / total) if total > 0 else (1.0 if unanswerable or not has_sufficient_context else 0.0)

    # Ground-truth alignment checks
    doc_hit: Optional[bool] = None
    page_hit: Optional[bool] = None

    if unanswerable:
        if has_sufficient_context and total > 0:
            failures.append("Unanswerable question unexpectedly produced citations.")
            doc_hit = False
        else:
            doc_hit = True
    else:
        cited_filenames = {c.filename for c in citations}
        expected_set = set(expected_documents)
        if expected_set:
            doc_hit = bool(cited_filenames.intersection(expected_set))
            if not doc_hit:
                failures.append(
                    f"Cited files {sorted(cited_filenames)} missed expected {sorted(expected_set)}."
                )
        if expected_page_number is not None:
            cited_pages = {c.page_number for c in citations if c.filename in expected_set}
            page_hit = expected_page_number in cited_pages
            if not page_hit:
                failures.append(
                    f"Cited pages {sorted(p for p in cited_pages if p is not None)} missed expected PDF page {expected_page_number}."
                )

    all_passed = invalid_count == 0 and (doc_hit is not False) and (page_hit is not False)
    return CitationEvaluationResult(
        citation_count=total,
        valid_citations=valid_count,
        invalid_citations=invalid_count,
        structural_accuracy=round(structural_accuracy, 4),
        ground_truth_document_hit=doc_hit,
        ground_truth_page_hit=page_hit,
        all_checks_passed=all_passed,
        failures=failures,
    )
