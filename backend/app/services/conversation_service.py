"""PostgreSQL conversation and message persistence service with ownership checks."""

from datetime import datetime, timezone
import logging
from typing import Any, List, Optional, Sequence, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User

logger = logging.getLogger(__name__)


def derive_conversation_title(question: str, max_len: int = 60) -> str:
    """Create a concise conversation title from the user's opening question."""
    cleaned = " ".join(question.split()).strip()
    if not cleaned:
        return "New Conversation"
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def create_conversation(
    db: Session,
    user: User,
    title: str = "New Conversation",
) -> Conversation:
    """Create and persist a new conversation owned by user."""
    conv = Conversation(user_id=user.id, title=title.strip() or "New Conversation")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def list_user_conversations(db: Session, user: User) -> List[Conversation]:
    """List all conversations owned by user, most recently updated first."""
    return list(
        db.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc())
        ).all()
    )


def get_owned_conversation(
    db: Session,
    user: User,
    conversation_id: uuid.UUID,
) -> Conversation:
    """Fetch a conversation strictly owned by user; return 404 otherwise."""
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.id,
        )
    )
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return conv


def get_recent_history(
    db: Session,
    conversation_id: uuid.UUID,
    limit: int = 6,
) -> List[Tuple[str, str]]:
    """Return chronological (role, content) pairs for the latest messages."""
    if limit <= 0:
        return []
    recent_desc = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        ).all()
    )
    recent_desc.reverse()
    return [(msg.role, msg.content) for msg in recent_desc]


def persist_chat_exchange(
    db: Session,
    user: User,
    question: str,
    answer: str,
    sources_json: Optional[List[dict[str, Any]]],
    conversation: Optional[Conversation] = None,
) -> Tuple[Conversation, Message, Message]:
    """Persist user question and assistant answer atomically after generation succeeds."""
    try:
        target_conv = conversation
        if target_conv is None:
            target_conv = Conversation(
                user_id=user.id,
                title=derive_conversation_title(question),
            )
            db.add(target_conv)
            db.flush()
        else:
            target_conv.updated_at = datetime.now(timezone.utc)

        user_msg = Message(
            conversation_id=target_conv.id,
            role="user",
            content=question,
            sources_json=None,
        )
        assistant_msg = Message(
            conversation_id=target_conv.id,
            role="assistant",
            content=answer,
            sources_json=sources_json,
        )
        db.add_all([user_msg, assistant_msg])
        db.commit()
        db.refresh(target_conv)
        db.refresh(user_msg)
        db.refresh(assistant_msg)
        return target_conv, user_msg, assistant_msg
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Failed persisting chat exchange to PostgreSQL: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save conversation messages.",
        ) from exc


def delete_owned_conversation(
    db: Session,
    user: User,
    conversation_id: uuid.UUID,
) -> None:
    """Delete a user-owned conversation and cascade-delete its messages."""
    conv = get_owned_conversation(db=db, user=user, conversation_id=conversation_id)
    db.delete(conv)
    db.commit()
