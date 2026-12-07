"""Protected conversation management and message history endpoints."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.session import get_db
from app.models.user import User
from app.schemas.chat import SourceCitationSchema
from app.schemas.conversations import (
    ConversationCreateRequest,
    ConversationDeleteResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationResponse,
    MessageResponse,
)
from app.services.conversation_service import (
    create_conversation,
    delete_owned_conversation,
    get_owned_conversation,
    list_user_conversations,
)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    """List all conversations belonging to the authenticated user."""
    convs = list_user_conversations(db=db, user=current_user)
    items = [ConversationResponse.model_validate(c) for c in convs]
    return ConversationListResponse(items=items, total=len(items))


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_new_conversation(
    payload: ConversationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Create a new empty conversation owned by the authenticated user."""
    conv = create_conversation(db=db, user=current_user, title=payload.title)
    return ConversationResponse.model_validate(conv)


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    """Retrieve a user-owned conversation with its chronological message history."""
    conv = get_owned_conversation(
        db=db,
        user=current_user,
        conversation_id=conversation_id,
    )
    messages = [
        MessageResponse(
            id=msg.id,
            conversation_id=msg.conversation_id,
            role=msg.role,
            content=msg.content,
            sources=[
                SourceCitationSchema(**src)
                for src in (msg.sources_json or [])
            ],
            created_at=msg.created_at,
        )
        for msg in conv.messages
    ]
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=messages,
    )


@router.delete("/{conversation_id}", response_model=ConversationDeleteResponse)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDeleteResponse:
    """Delete a user-owned conversation and its persisted messages."""
    delete_owned_conversation(
        db=db,
        user=current_user,
        conversation_id=conversation_id,
    )
    return ConversationDeleteResponse(
        id=conversation_id,
        deleted=True,
        message="Conversation deleted successfully.",
    )
