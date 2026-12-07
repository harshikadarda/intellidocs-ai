"""Protected document management API endpoints."""

import uuid

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_current_user,
    get_embedding_service,
    get_storage_provider,
    get_vector_store,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.documents import (
    DocumentDeleteResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from app.services.document_service import (
    delete_owned_document,
    get_owned_document,
    ingest_uploaded_document,
    list_user_documents,
    load_document_chunks,
)
from app.services.embedding_service import EmbeddingProvider
from app.services.storage_service import StorageProvider
from app.services.vector_store import VectorStore

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    response: Response,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_service: EmbeddingProvider = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    storage_provider: StorageProvider = Depends(get_storage_provider),
) -> DocumentUploadResponse:
    """Upload, validate, extract, chunk, embed, and index a PDF or TXT document."""
    file_bytes = await file.read()
    doc, is_duplicate, message = ingest_uploaded_document(
        db=db,
        user=current_user,
        raw_filename=file.filename,
        file_bytes=file_bytes,
        settings=settings,
        embedding_service=embedding_service,
        vector_store=vector_store,
        storage_provider=storage_provider,
    )
    if is_duplicate:
        response.status_code = status.HTTP_200_OK

    return DocumentUploadResponse(
        id=doc.id,
        filename=doc.filename,
        file_type=doc.file_type,
        file_hash=doc.file_hash,
        file_size=doc.file_size,
        status=doc.status,
        chunk_count=doc.chunk_count,
        created_at=doc.created_at,
        duplicate=is_duplicate,
        message=message,
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    """List all documents belonging to the authenticated user."""
    docs = list_user_documents(db=db, user=current_user)
    items = [DocumentResponse.model_validate(doc) for doc in docs]
    return DocumentListResponse(items=items, total=len(items))


@router.get("/{document_id}", response_model=DocumentDetailResponse)
def get_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage_provider: StorageProvider = Depends(get_storage_provider),
) -> DocumentDetailResponse:
    """Retrieve metadata and extracted chunks for a user-owned document."""
    doc = get_owned_document(db=db, user=current_user, document_id=document_id)
    chunks = load_document_chunks(
        doc=doc,
        settings=settings,
        storage_provider=storage_provider,
    )
    base = DocumentResponse.model_validate(doc)
    return DocumentDetailResponse(**base.model_dump(), chunks=chunks)


@router.delete("/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    vector_store: VectorStore = Depends(get_vector_store),
    storage_provider: StorageProvider = Depends(get_storage_provider),
) -> DocumentDeleteResponse:
    """Delete a user-owned document, its vectors, and storage artifacts."""
    delete_owned_document(
        db=db,
        user=current_user,
        document_id=document_id,
        settings=settings,
        vector_store=vector_store,
        storage_provider=storage_provider,
    )
    return DocumentDeleteResponse(
        id=document_id,
        deleted=True,
        message="Document and associated vectors deleted successfully.",
    )
