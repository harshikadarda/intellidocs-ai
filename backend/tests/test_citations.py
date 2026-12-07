"""Unit tests for source citation formatting and answer validation."""

import uuid

import pytest

from app.services.citation_service import (
    INSUFFICIENT_CONTEXT_ANSWER,
    SourceCitation,
    format_citations,
    validate_rag_answer,
)
from app.services.vector_store import VectorSearchMatch


def test_format_citations_handles_pdf_txt_multiple_docs_and_deduplication() -> None:
    """PDF keeps 1-based page_number, TXT uses None, duplicates removed, excerpts preserved."""
    pdf_id = uuid.uuid4()
    txt_id = uuid.uuid4()
    user_id = uuid.uuid4()

    pdf_match = VectorSearchMatch(
        chunk_id=f"{pdf_id}:p4:c2",
        document_id=pdf_id,
        user_id=user_id,
        filename="HR_Policy.pdf",
        page_number=4,
        chunk_index=2,
        text="Full-time employees receive 20 paid vacation days annually.",
        distance=0.12,
        similarity=0.88,
    )
    dup_match = VectorSearchMatch(
        chunk_id=f"{pdf_id}:p4:c2",
        document_id=pdf_id,
        user_id=user_id,
        filename="HR_Policy.pdf",
        page_number=4,
        chunk_index=2,
        text="Full-time employees receive 20 paid vacation days annually.",
        distance=0.12,
        similarity=0.88,
    )
    txt_match = VectorSearchMatch(
        chunk_id=f"{txt_id}:p1:c0",
        document_id=txt_id,
        user_id=user_id,
        filename="Handbook_Notes.txt",
        page_number=1,
        chunk_index=0,
        text="Carryover of up to 5 unused days is allowed.",
        distance=0.20,
        similarity=0.80,
    )

    citations = format_citations(
        [pdf_match, dup_match, txt_match],
        document_file_types={pdf_id: "pdf", txt_id: "txt"},
    )

    assert len(citations) == 2
    assert citations[0].document_id == pdf_id
    assert citations[0].filename == "HR_Policy.pdf"
    assert citations[0].page_number == 4
    assert citations[0].chunk_id == f"{pdf_id}:p4:c2"
    assert "20 paid vacation days" in citations[0].relevant_excerpt

    # TXT document must represent page_number as None rather than inventing page 1
    assert citations[1].document_id == txt_id
    assert citations[1].filename == "Handbook_Notes.txt"
    assert citations[1].page_number is None
    assert citations[1].chunk_id == f"{txt_id}:p1:c0"
    assert "Carryover" in citations[1].relevant_excerpt


def test_validate_rag_answer_rejects_fabricated_citations_and_handles_empty() -> None:
    """validate_rag_answer catches fabricated chunk IDs and flags insufficient info."""
    doc_id = uuid.uuid4()
    real_match = VectorSearchMatch(
        chunk_id=f"{doc_id}:p1:c0",
        document_id=doc_id,
        user_id=uuid.uuid4(),
        filename="Policy.pdf",
        page_number=1,
        chunk_index=0,
        text="Policy text.",
        distance=0.1,
        similarity=0.9,
    )
    fake_citation = SourceCitation(
        document_id=doc_id,
        filename="Invented.pdf",
        page_number=99,
        chunk_id="fabricated-chunk-id",
        relevant_excerpt="Fabricated excerpt",
    )

    with pytest.raises(ValueError, match="does not match"):
        validate_rag_answer("Answer", [real_match], [fake_citation])

    ans_empty, sufficient_empty = validate_rag_answer("Some text", [], [])
    assert ans_empty == INSUFFICIENT_CONTEXT_ANSWER
    assert sufficient_empty is False

    real_cit = format_citations([real_match], {doc_id: "pdf"})
    ans_ok, sufficient_ok = validate_rag_answer(
        "Employees get 20 days [Policy.pdf, p. 1].",
        [real_match],
        real_cit,
    )
    assert sufficient_ok is True
    assert "20 days" in ans_ok
