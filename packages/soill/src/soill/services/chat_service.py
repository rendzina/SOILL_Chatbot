"""
Chat orchestration: RAG answer, citation filtering, and conversation logging.

**Created:** 07-06-2026 (UK style).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Sequence

from .. import config as cfg
from .. import site_directory
from .. import time_sensitive
from ..citations import (
    enforce_allowed_links,
    find_urls,
    sources_cited_in_answer,
    split_suggested_questions,
)
from ..chat_history import ChatTurn
from ..conversation_log import log_interaction
from ..markdown_tables import normalise_markdown_tables
from ..rag import SourceRef, answer_question
from ..user_identity import ClientMetadata

logger = logging.getLogger(__name__)


@dataclass
class ChatSource:
    label: int
    chunk_id: str
    source_path: str
    filename: str
    location_type: str
    location_start: int
    location_end: int
    preview: str
    title: str | None = None
    public_url: str | None = None
    is_public: bool = False


@dataclass
class ChatResponse:
    answer: str
    sources: list[ChatSource]
    top_k: int
    suggested_questions: list[str] | None = None
    error: str | None = None
    message_id: int | None = None  # Conversation row ID, used to attach feedback.
    no_answer: bool = False


def _source_ref_to_chat_source(source: SourceRef) -> ChatSource:
    path = source.source_path or ""
    return ChatSource(
        label=source.label,
        chunk_id=source.chunk_id,
        source_path=path,
        filename=os.path.basename(path) if path else "unknown",
        location_type=source.location_type,
        location_start=source.location_start,
        location_end=source.location_end,
        preview=source.preview,
        title=source.title,
        public_url=source.public_url,
        is_public=source.is_public,
    )


def _allowed_links(
    sources: list[SourceRef],
    history: Sequence[ChatTurn] | None,
) -> set[str]:
    """
    Web addresses the answer may contain: those shown to the model in this
    turn's excerpts, the time-sensitive redirect pages, and any address in an
    earlier answer in the same thread (those came from earlier context).
    """
    allowed: set[str] = set(time_sensitive.redirect_urls())
    allowed.update(site_directory.all_urls())
    allowed.update(s.public_url for s in sources if s.public_url)
    for turn in history or ():
        allowed.update(find_urls(turn.answer))
    return allowed


class ChatService:
    """Process user queries via RAG and return structured responses."""

    def chat(
        self,
        message: str,
        *,
        history: Sequence[ChatTurn] | None = None,
        client: ClientMetadata | None = None,
        top_k: int | None = None,
    ) -> ChatResponse:
        text = (message or "").strip()
        if not text:
            return ChatResponse(answer="", sources=[], top_k=int(top_k or cfg.RAG_TOP_K))

        k = int(top_k or cfg.RAG_TOP_K)
        try:
            result = answer_question(text, top_k=k, history=history)
        except (FileNotFoundError, RuntimeError) as exc:
            log_interaction(question=text, answer=None, error=str(exc), client=client)
            return ChatResponse(
                answer=str(exc),
                sources=[],
                top_k=k,
                error=str(exc),
            )
        except Exception as exc:
            log_interaction(question=text, answer=None, error=str(exc), client=client)
            return ChatResponse(
                answer=f"An unexpected error occurred: {exc}",
                sources=[],
                top_k=k,
                error=str(exc),
            )

        answer_text, suggested = split_suggested_questions(result.answer)
        if result.no_answer:
            suggested = []
            chat_sources: list[ChatSource] = []
        else:
            allowed_links = _allowed_links(result.sources, history)
            answer_text, removed_links = enforce_allowed_links(answer_text, allowed_links)
            if removed_links:
                logger.warning(
                    "Removed %d web address(es) not found in the context: %s",
                    len(removed_links),
                    ", ".join(removed_links),
                )
            answer_text = normalise_markdown_tables(answer_text)
            cited = sources_cited_in_answer(answer_text, result.sources)
            chat_sources = [_source_ref_to_chat_source(s) for s in cited]

        message_id = log_interaction(
            question=text,
            answer=answer_text,
            cited_sources_count=len(chat_sources),
            no_answer=result.no_answer,
            client=client,
        )

        return ChatResponse(
            answer=answer_text,
            sources=chat_sources,
            top_k=result.top_k,
            suggested_questions=suggested,
            message_id=message_id,
            no_answer=result.no_answer,
        )
