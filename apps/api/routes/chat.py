"""
Chat API routes.

**Created:** 07-06-2026 (UK style).
"""

from __future__ import annotations

import uuid
import logging
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from soill import config as cfg
from soill.conversation_log import fetch_recent_turns, record_feedback
from soill.services import ChatService, ChatSource
from soill.user_identity import metadata_from_environ

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

chat_service = ChatService()


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: Optional[str] = None


class ChatSourceResponse(BaseModel):
    label: int
    chunk_id: str
    filename: str
    source_path: str
    location_type: str
    location_start: int
    location_end: int
    preview: str
    title: Optional[str] = None
    public_url: Optional[str] = None
    is_public: bool = False


class ChatResponseBody(BaseModel):
    answer: str
    sources: list[ChatSourceResponse]
    session_id: str
    suggested_questions: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    message_id: Optional[int] = None
    no_answer: bool = False


class FeedbackRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    message_id: int = Field(..., ge=1)
    rating: Literal["up", "down", "none"]
    reason: Optional[str] = Field(default=None, max_length=100)
    comment: Optional[str] = Field(default=None, max_length=500)


class FeedbackResponseBody(BaseModel):
    ok: bool = True


def _to_source_response(source: ChatSource) -> ChatSourceResponse:
    return ChatSourceResponse(
        label=source.label,
        chunk_id=source.chunk_id,
        filename=source.filename,
        source_path=source.source_path,
        location_type=source.location_type,
        location_start=source.location_start,
        location_end=source.location_end,
        preview=source.preview,
        title=source.title,
        public_url=source.public_url,
        is_public=source.is_public,
    )


def _request_environ(request: Request) -> dict:
    scope = request.scope
    headers = request.headers
    environ = {
        "REMOTE_ADDR": scope.get("client", ("", 0))[0] if scope.get("client") else "",
        "HTTP_USER_AGENT": headers.get("user-agent", ""),
        "HTTP_X_FORWARDED_FOR": headers.get("x-forwarded-for", ""),
        "X-Forwarded-For": headers.get("x-forwarded-for", ""),
    }
    return environ


@router.post("/chat", response_model=ChatResponseBody)
async def chat(request: Request, body: ChatRequest) -> ChatResponseBody:
    session_id = (body.session_id or "").strip() or str(uuid.uuid4())
    client = metadata_from_environ(
        thread_id=session_id,
        session_id=session_id,
        environ=_request_environ(request),
        client_type="api",
    )

    history = []
    if cfg.CHAT_HISTORY_ENABLED:
        history = fetch_recent_turns(session_id)

    response = chat_service.chat(
        body.message.strip(),
        history=history,
        client=client,
    )

    return ChatResponseBody(
        answer=response.answer,
        sources=[_to_source_response(s) for s in response.sources],
        session_id=session_id,
        suggested_questions=response.suggested_questions or [],
        error=response.error,
        message_id=response.message_id,
        no_answer=response.no_answer,
    )


@router.post("/feedback", response_model=FeedbackResponseBody)
async def feedback(body: FeedbackRequest) -> FeedbackResponseBody:
    """
    Record a helpful / not helpful rating for one answer.

    Deliberately ``async def`` like ``/chat``: the shared database connection is
    then only used from the event loop thread.
    """
    try:
        found = record_feedback(
            body.message_id,
            body.session_id.strip(),
            body.rating,
            reason=body.reason,
            comment=body.comment,
        )
    except Exception as exc:
        logger.error("Failed to save feedback: %s", exc, exc_info=True)
        raise HTTPException(status_code=503, detail="Feedback could not be saved.") from exc
    if not found:
        raise HTTPException(status_code=404, detail="Answer not found for this session.")
    return FeedbackResponseBody()
