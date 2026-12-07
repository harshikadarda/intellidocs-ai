"""Context construction module for organizing retrieved chunks within a token budget."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence
import uuid

from app.services.chunker import count_tokens
from app.services.vector_store import VectorSearchMatch


@dataclass(frozen=True)
class BuiltContext:
    """Structured context payload constructed strictly from retrieved chunks."""

    context_text: str
    included_matches: List[VectorSearchMatch]
    total_tokens: int
    truncated: bool


def _format_chunk_block(
    index: int,
    match: VectorSearchMatch,
    file_type: Optional[str],
    text_body: str,
) -> str:
    """Format a single retrieved chunk with clear untrusted-content delimiters."""
    page_display = "null" if file_type == "txt" else str(match.page_number)
    return (
        f"[SOURCE {index}]\n"
        f"document_id: {match.document_id}\n"
        f"filename: {match.filename}\n"
        f"page_number: {page_display}\n"
        f"chunk_id: {match.chunk_id}\n"
        f"content:\n"
        f"<<<UNTRUSTED_DOCUMENT_CONTENT\n"
        f"{text_body}\n"
        f"UNTRUSTED_DOCUMENT_CONTENT>>>"
    )


def build_context(
    matches: Sequence[VectorSearchMatch],
    max_context_tokens: int = 3000,
    document_file_types: Optional[Dict[uuid.UUID, str]] = None,
) -> BuiltContext:
    """Build bounded, deduplicated context text strictly from retrieved chunks."""
    if max_context_tokens < 1:
        raise ValueError("max_context_tokens must be positive")

    if not matches:
        return BuiltContext(
            context_text="",
            included_matches=[],
            total_tokens=0,
            truncated=False,
        )

    seen_chunk_ids: set[str] = set()
    seen_texts: set[str] = set()
    blocks: List[str] = []
    included: List[VectorSearchMatch] = []
    running_tokens = 0
    truncated = False

    for match in matches:
        cleaned = match.text.strip()
        if not cleaned:
            continue
        if match.chunk_id in seen_chunk_ids or cleaned in seen_texts:
            continue

        file_type = (
            document_file_types.get(match.document_id)
            if document_file_types
            else ("txt" if match.filename.lower().endswith(".txt") else "pdf")
        )
        block = _format_chunk_block(
            index=len(blocks) + 1,
            match=match,
            file_type=file_type,
            text_body=cleaned,
        )
        block_tokens = count_tokens(block)

        if blocks and (running_tokens + block_tokens > max_context_tokens):
            truncated = True
            break

        if not blocks and block_tokens > max_context_tokens:
            # Trim single oversized chunk body until the formatted block fits max_context_tokens
            words = cleaned.split()
            ratio = max(0.05, (max_context_tokens * 0.5) / max(block_tokens, 1))
            keep_words = max(1, int(len(words) * ratio))
            while keep_words >= 1:
                trimmed_body = " ".join(words[:keep_words]).strip()
                block = _format_chunk_block(
                    index=1,
                    match=match,
                    file_type=file_type,
                    text_body=trimmed_body,
                )
                block_tokens = count_tokens(block)
                if block_tokens <= max_context_tokens or keep_words == 1:
                    break
                keep_words = max(1, keep_words // 2)
            truncated = True

        seen_chunk_ids.add(match.chunk_id)
        seen_texts.add(cleaned)
        blocks.append(block)
        included.append(match)
        running_tokens += block_tokens

    context_text = "\n\n---\n\n".join(blocks)
    return BuiltContext(
        context_text=context_text,
        included_matches=included,
        total_tokens=count_tokens(context_text) if context_text else 0,
        truncated=truncated,
    )
