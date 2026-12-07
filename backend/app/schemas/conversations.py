"""Pydantic schemas for conversation management and message history."""

from datetime import datetime
from typing import List, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.chat import SourceCitationSchema


class ConversationCreateRequest(BaseModel):
    """Payload to create a new conversation thread."""

    title: str = Field(default="New Conversation", min_length=1, max_length=255)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        cleaned = value.strip()
        return cleaned or "New Conversation"


class MessageResponse(BaseModel):
    """Persisted user or assistant message."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    sources: List[SourceCitationSchema] = Field(default_factory=list)
    created_at: datetime


class ConversationResponse(BaseModel):
    """Conversation summary metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    """Conversation metadata with chronological message history."""

    messages: List[MessageResponse] = Field(default_factory=list)


class ConversationListResponse(BaseModel):
    """List of conversations owned by the authenticated user."""

    items: List[ConversationResponse]
    total: int


class ConversationDeleteResponse(BaseModel):
    """Confirmation returned after deleting a conversation."""

    id: uuid.UUID
    deleted: bool
    message: str
