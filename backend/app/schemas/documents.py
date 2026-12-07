"""Pydantic schemas for document upload, listing, inspection, and deletion."""

from datetime import datetime
from typing import List
import uuid

from pydantic import BaseModel, ConfigDict


class ChunkSummary(BaseModel):
    """Non-sensitive preview of an extracted document chunk."""

    chunk_id: str
    page_number: int
    chunk_index: int
    token_count: int
    text: str


class DocumentResponse(BaseModel):
    """Public document metadata (never exposes local filesystem storage paths)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    file_type: str
    file_hash: str
    file_size: int
    status: str
    chunk_count: int
    created_at: datetime


class DocumentUploadResponse(DocumentResponse):
    """Response returned after uploading and processing a document."""

    duplicate: bool = False
    message: str


class DocumentDetailResponse(DocumentResponse):
    """Detailed document metadata including extracted chunk records."""

    chunks: List[ChunkSummary] = []


class DocumentListResponse(BaseModel):
    """List of documents owned by the authenticated user."""

    items: List[DocumentResponse]
    total: int


class DocumentDeleteResponse(BaseModel):
    """Confirmation returned after deleting a document and its artifacts."""

    id: uuid.UUID
    deleted: bool
    message: str
