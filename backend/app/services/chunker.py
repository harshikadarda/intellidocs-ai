"""Token-aware text chunking with configurable chunk size, overlap, and metadata."""

from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any, List
import uuid

import tiktoken

from app.services.document_extractor import PageContent


@dataclass(frozen=True)
class DocumentChunk:
    """Single chunk produced from an extracted page with full traceability metadata."""

    chunk_id: str
    document_id: uuid.UUID
    user_id: uuid.UUID
    filename: str
    page_number: int
    chunk_index: int
    token_count: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize chunk metadata into JSON-compatible primitives."""
        payload = asdict(self)
        payload["document_id"] = str(self.document_id)
        payload["user_id"] = str(self.user_id)
        return payload


@lru_cache(maxsize=1)
def _get_encoding():
    """Load cl100k_base BPE tokenizer for token-aware splitting."""
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """Count BPE tokens in text using cl100k_base (with word fallback if unavailable)."""
    if not text:
        return 0
    try:
        return len(_get_encoding().encode(text))
    except Exception:
        return len(text.split())


def chunk_pages(
    pages: List[PageContent],
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    filename: str,
    chunk_size_tokens: int = 500,
    chunk_overlap_tokens: int = 100,
) -> List[DocumentChunk]:
    """Split extracted pages into overlapping token-aware chunks preserving metadata."""
    if chunk_size_tokens <= 0:
        raise ValueError("chunk_size_tokens must be positive")
    if chunk_overlap_tokens < 0 or chunk_overlap_tokens >= chunk_size_tokens:
        raise ValueError("chunk_overlap_tokens must be >= 0 and < chunk_size_tokens")

    try:
        encoding = _get_encoding()
    except Exception:
        encoding = None

    step = chunk_size_tokens - chunk_overlap_tokens
    chunks: List[DocumentChunk] = []
    chunk_index = 0

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        if encoding is not None:
            tokens = encoding.encode(text)
            if not tokens:
                continue
            start = 0
            while start < len(tokens):
                end = min(start + chunk_size_tokens, len(tokens))
                chunk_tokens = tokens[start:end]
                chunk_text = encoding.decode(chunk_tokens).strip()
                if chunk_text:
                    chunks.append(
                        DocumentChunk(
                            chunk_id=f"{document_id}:p{page.page_number}:c{chunk_index}",
                            document_id=document_id,
                            user_id=user_id,
                            filename=filename,
                            page_number=page.page_number,
                            chunk_index=chunk_index,
                            token_count=len(chunk_tokens),
                            text=chunk_text,
                        )
                    )
                    chunk_index += 1
                if end == len(tokens):
                    break
                start += step
        else:
            words = text.split()
            start = 0
            while start < len(words):
                end = min(start + chunk_size_tokens, len(words))
                chunk_words = words[start:end]
                chunk_text = " ".join(chunk_words).strip()
                if chunk_text:
                    chunks.append(
                        DocumentChunk(
                            chunk_id=f"{document_id}:p{page.page_number}:c{chunk_index}",
                            document_id=document_id,
                            user_id=user_id,
                            filename=filename,
                            page_number=page.page_number,
                            chunk_index=chunk_index,
                            token_count=len(chunk_words),
                            text=chunk_text,
                        )
                    )
                    chunk_index += 1
                if end == len(words):
                    break
                start += step

    return chunks
