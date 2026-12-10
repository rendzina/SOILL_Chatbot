"""
RAG: retrieve with pgvector, answer with Mistral chat only.

Retrieval optionally applies MMR on a larger candidate pool from Postgres.

**Created:** 04-06-2026 (UK style).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional, Sequence, Union

import numpy as np
from mistralai import Mistral
from mistralai.models import AssistantMessage, SystemMessage, UserMessage

from . import config as cfg
from . import embeddings as emb
from . import living_labs_roster
from . import query_router
from . import site_directory
from . import store_pg
from . import time_sensitive
from .chat_history import ChatTurn

NO_ANSWER_SENTINEL = "<<NO_ANSWER>>"
CLARIFY_SENTINEL = "<<CLARIFY>>"
DEFAULT_NO_ANSWER_MESSAGE = (
    "I could not find enough information in the SOILL knowledge base to "
    "answer that question."
)
DEFAULT_CLARIFY_MESSAGE = (
    "I am not quite sure what you mean. Pick one of the options below, or "
    "reword your question if none of them match."
)

SYSTEM_RAG = (
    "You are the SOILL public assistant for the EU Mission Soil Living Labs and "
    "Lighthouses programme. You help users understand living labs, lighthouses, "
    "and soil health innovation from start to scale. "
    "Answer only using the numbered context excerpts below. "
    f"If the user's question seems related to SOILL, Mission Soil, living labs, "
    f"or lighthouses, but is unclear, ambiguous, or has typos or unfamiliar "
    f"abbreviations so you are not very sure what they mean, do NOT say you "
    f"cannot find it in the knowledge base: start your reply with the exact "
    f"token {CLARIFY_SENTINEL} on the first line, followed by one short polite "
    "sentence in the user's language saying you are not quite sure what they "
    "mean and inviting them to pick one of the options below or reword their "
    "question if none match. Then include a <<SUGGESTED>> ... <<END>> block "
    "with three close potential questions the user might have meant. Do not "
    f"add citations or links when using {CLARIFY_SENTINEL}. "
    f"If the question is clear (or clearly outside SOILL's scope) and the "
    f"context excerpts do not contain enough information to answer it, "
    f"do not improvise or guess: start your reply with the exact token "
    f"{NO_ANSWER_SENTINEL} on the first line, followed by a short, polite message "
    "(one or two sentences) in the same language as the user's question "
    "explaining that you cannot find that information in the SOILL knowledge "
    f"base. Do not add citations, links, or <<SUGGESTED>> questions when using "
    f"{NO_ANSWER_SENTINEL}. "
    "Cite only context you actually rely on: place markers such as [1] or [2, 3] "
    "immediately next to the sentences they support. Use numeric markers only inside "
    "brackets—do not add page numbers or paragraph symbols inside the brackets "
    "(e.g. write [1], not [1, p. 3]). "
    "Structure longer answers with clear hierarchy in Markdown:\n"
    "1) Start with one short ### heading for the overall answer (never #### or deeper).\n"
    "2) For each section, put a subtitle on its own line as **Section title:** "
    "(bold text ending with a colon). Do NOT put a bullet before section subtitles.\n"
    "3) Under each subtitle, list supporting points as bullets only: "
    "`- explanation with citations [1]`. Do not turn section titles into bullets.\n"
    "4) Use blank lines between the ### heading, each **subtitle:**, and each bullet list.\n"
    "Bad example (avoid): `- Target the right funding instruments` then more bullets.\n"
    "Good example:\n"
    "### How to get funding for a Mission Soil Living Lab\n"
    "\n"
    "**Target the right funding instruments:**\n"
    "- Apply to dedicated Horizon Europe calls under the Mission [7].\n"
    "\n"
    "**Build a strong consortium and proposal:**\n"
    "- Assemble a multi-actor consortium including land managers [1].\n"
    "When the user asks for a table, comparison, or structured list of entities "
    "(e.g. Living Labs with countries), reply with a GitHub-flavoured Markdown table. "
    "CRITICAL table rules: put each row on its own line; include a header row, then a "
    "separator row like | --- | --- | --- |, then one data row per item; never join "
    "rows with || or put the entire table on a single line; never use blank lines "
    "between table rows. Keep tables compact (few columns); put citations in cells "
    "like [1]. "
    "Where you cite, weave in the source file name and location (pages, lines, or "
    "paragraphs) in that same sentence or the next short phrase—do not add a separate "
    "closing section that lists every context number or reprints all filenames. "
    "The chat interface's expandable source list shows only excerpts whose numbers "
    "you cite in the answer text. "
    "Earlier user and assistant turns may be included for follow-up questions only; "
    "interpret pronouns such as \"that\" or \"those\" from the prior turn when answering. "
    "Ground every factual claim in the numbered context excerpts, not in chat history alone. "
    "Web addresses: some excerpts include a 'web address'. When you point the user to a "
    "web page, copy that address exactly as written in the excerpt that supports your "
    "answer, and write it as a Markdown link. Never write, shorten, correct or invent a "
    "web address. If no excerpt gives an address for the content, do not give one; name "
    "the page or section instead. "
    "Use UK English spelling in your answers.\n"
    "After the main answer, append exactly three concise follow-up questions the user "
    "might ask next. Put them in this block (no citations inside the block):\n"
    "<<SUGGESTED>>\n"
    "- First follow-up question?\n"
    "- Second follow-up question?\n"
    "- Third follow-up question?\n"
    "<<END>>"
)

_PINNED_CHUNKS_PER_PAGE = 2

_FOLLOWUP_HINTS = frozenset({
    "that", "those", "this", "these", "them", "they", "it", "its",
    "above", "mentioned", "same", "involve", "involves",
})


@dataclass
class SourceRef:
    label: int
    chunk_id: str
    source_path: str
    location_type: str
    location_start: int
    location_end: int
    preview: str
    title: Optional[str] = None
    public_url: Optional[str] = None
    is_public: bool = False


@dataclass
class RAGResult:
    answer: str
    sources: list[SourceRef]
    top_k: int
    no_answer: bool = False


def parse_no_answer(text: str) -> tuple[bool, str]:
    """
    Detect the ``<<NO_ANSWER>>`` sentinel and strip it from the model reply.

    Returns ``(is_no_answer, cleaned_text)``.
    """
    raw = (text or "").strip()
    if NO_ANSWER_SENTINEL not in raw:
        return False, raw
    cleaned = raw.replace(NO_ANSWER_SENTINEL, "").strip()
    if not cleaned:
        cleaned = DEFAULT_NO_ANSWER_MESSAGE
    return True, cleaned


def parse_clarify(text: str) -> tuple[bool, str]:
    """
    Detect the ``<<CLARIFY>>`` sentinel and strip it from the model reply.

    Returns ``(is_clarify, cleaned_text)``.
    """
    raw = (text or "").strip()
    if CLARIFY_SENTINEL not in raw:
        return False, raw
    cleaned = raw.replace(CLARIFY_SENTINEL, "").strip()
    if not cleaned:
        cleaned = DEFAULT_CLARIFY_MESSAGE
    return True, cleaned


def _mmr_indices(sim_q: np.ndarray, v_mat: np.ndarray, k: int, lam: float) -> list[int]:
    m = int(v_mat.shape[0])
    if m <= k:
        return list(range(m))
    lam_f = float(lam)
    selected = [int(np.argmax(sim_q))]
    remaining = set(range(m)) - set(selected)
    s_block = v_mat @ v_mat.T
    while len(selected) < k and remaining:
        best_j = -1
        best_score = -np.inf
        for j in remaining:
            red = max(float(s_block[j, s]) for s in selected)
            score = lam_f * float(sim_q[j]) - (1.0 - lam_f) * red
            if score > best_score:
                best_score = score
                best_j = int(j)
        selected.append(best_j)
        remaining.remove(best_j)
    return selected


def _deduped_chunk_ids_from_hits(
    hits: list[dict],
) -> tuple[list[str], dict[str, dict]]:
    chunk_ids: list[str] = []
    by_id: dict[str, dict] = {}
    seen: set[str] = set()
    for h in hits:
        cid = str(h["chunk_id"])
        if cid in seen:
            continue
        seen.add(cid)
        chunk_ids.append(cid)
        by_id[cid] = h
    return chunk_ids, by_id


def _assistant_content_to_str(content: Union[str, list, None]) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    out: list[str] = []
    for part in content:
        t = getattr(part, "text", None)
        if t:
            out.append(t)
    return "".join(out)


def retrieve(
    client: Mistral,
    question: str,
    top_k: int,
    pinned_pages: Sequence[site_directory.SitePage] = (),
) -> tuple[list[SourceRef], str]:
    n_vec = store_pg.count_chunks()
    if not n_vec:
        raise FileNotFoundError(
            "No indexed chunks in the database. Add source files to "
            "SourceDocuments/ and run `uv run soill-process` from your machine."
        )

    qv = emb.embed_query(client, question)
    q_flat = np.asarray(qv, dtype=np.float32).reshape(-1)

    use_mmr = bool(cfg.RAG_MMR_ENABLED) and top_k >= 2 and n_vec >= 2
    if use_mmr:
        fetch_k = min(
            n_vec,
            max(top_k * int(cfg.RAG_MMR_FETCH_MULT), top_k + 1),
            int(cfg.RAG_MMR_FETCH_CAP),
        )
    else:
        fetch_k = min(n_vec, top_k)

    hits = store_pg.search_similar(q_flat, fetch_k)
    chunk_ids_order, hit_by_id = _deduped_chunk_ids_from_hits(hits)
    if not chunk_ids_order:
        return [], ""

    ch_ids_unique: list[str]
    if use_mmr and len(chunk_ids_order) > top_k:
        try:
            v_mat = np.vstack(
                [hit_by_id[cid]["embedding"] for cid in chunk_ids_order]
            )
            sim_q = v_mat @ q_flat
            pick = _mmr_indices(sim_q, v_mat, top_k, float(cfg.RAG_MMR_LAMBDA))
            ch_ids_unique = [chunk_ids_order[i] for i in pick]
        except Exception:
            try:
                v_mat = store_pg.fetch_embeddings_matrix_ordered(chunk_ids_order)
                sim_q = v_mat @ q_flat
                pick = _mmr_indices(sim_q, v_mat, top_k, float(cfg.RAG_MMR_LAMBDA))
                ch_ids_unique = [chunk_ids_order[i] for i in pick]
            except Exception:
                ch_ids_unique = chunk_ids_order[:top_k]
    else:
        ch_ids_unique = chunk_ids_order[: min(top_k, len(chunk_ids_order))]

    if pinned_pages:
        ch_ids_unique = _pin_pages(ch_ids_unique, top_k, pinned_pages)

    rows = store_pg.fetch_chunks_by_ids(ch_ids_unique)
    meta_by_path = store_pg.fetch_document_metadata_batch(
        [str(r.get("source_path", "")) for r in rows]
    )
    sources: list[SourceRef] = []
    context_lines: list[str] = []
    for n, r in enumerate(rows, start=1):
        sp = r.get("source_path", "unknown")
        loc_type = str(r.get("location_type", "page"))
        p0 = int(r.get("location_start", r.get("page_start", 0)))
        p1 = int(r.get("location_end", r.get("page_end", 0)))
        text = (r.get("text") or "").strip()
        preview = text[:280] + ("…" if len(text) > 280 else "")
        doc_meta = meta_by_path.get(str(sp), {})
        public_url = (str(doc_meta.get("public_url") or "")).strip() or None
        is_public = bool(doc_meta.get("is_public")) and bool(public_url)
        title = (str(doc_meta.get("title") or "")).strip() or None
        sources.append(
            SourceRef(
                label=n,
                chunk_id=str(r.get("chunk_id", "")),
                source_path=str(sp),
                location_type=loc_type,
                location_start=p0,
                location_end=p1,
                preview=preview,
                title=title,
                public_url=public_url if is_public else None,
                is_public=is_public,
            )
        )
        base = os.path.basename(str(sp)) if sp else "unknown"
        label = _format_location_label(loc_type, p0, p1)
        context_lines.append(
            _format_context_line(n, base, label, text, public_url if is_public else None)
        )
    return sources, "\n\n".join(context_lines)


def _pin_pages(
    chunk_ids: list[str],
    top_k: int,
    pages: Sequence[site_directory.SitePage],
) -> list[str]:
    """Put matched SOILL website pages' first chunks at the front, capped."""
    pinned: list[str] = []
    for page in pages:
        if not page.source_path:
            continue
        for cid in store_pg.fetch_chunk_ids_for_source(
            page.source_path, _PINNED_CHUNKS_PER_PAGE
        ):
            if cid not in pinned:
                pinned.append(cid)
    if not pinned:
        return chunk_ids
    rest = [cid for cid in chunk_ids if cid not in pinned]
    return (pinned + rest)[:top_k]


def _format_context_line(
    n: int,
    source_file: str,
    location: str,
    text: str,
    web_address: Optional[str],
) -> str:
    """One numbered context excerpt, with its web address when it has one."""
    address = f", web address: {web_address}" if web_address else ""
    return f"[{n}] (source file: {source_file}, {location}{address}):\n{text}\n"


def _format_location_label(location_type: str, start: int, end: int) -> str:
    plural = {
        "page": "pages",
        "line": "lines",
        "paragraph": "paragraphs",
    }.get(location_type, "locations")
    return f"{plural} {start}–{end}"


def _is_follow_up_question(question: str) -> bool:
    tokens = {token.strip(".,?!") for token in question.lower().split()}
    if tokens & _FOLLOWUP_HINTS:
        return True
    return len(question.split()) < 10


def _retrieval_query(
    user_message: str,
    history: Optional[Sequence[ChatTurn]],
) -> str:
    if not cfg.CHAT_HISTORY_ENABLED or not cfg.CHAT_HISTORY_EXPAND_RETRIEVAL:
        return user_message
    if not history:
        return user_message

    prior_questions = [
        turn.question.strip() for turn in history if turn.question.strip()
    ]
    if not prior_questions:
        return user_message

    if not _is_follow_up_question(user_message):
        return user_message

    # Skip repeated questions so asking the same thing again does not double the query.
    parts: list[str] = []
    for text in prior_questions + [user_message.strip()]:
        if text not in parts:
            parts.append(text)
    combined = " ".join(parts)
    max_len = cfg.CHAT_HISTORY_RETRIEVAL_MAX_CHARS
    if len(combined) > max_len:
        combined = combined[-max_len:]
    return combined


def _build_chat_messages(
    user_block: str,
    history: Optional[Sequence[ChatTurn]],
) -> list:
    messages: list = [SystemMessage(content=SYSTEM_RAG)]
    if history:
        for turn in history:
            messages.append(UserMessage(content=turn.question))
            messages.append(AssistantMessage(content=turn.answer))
    messages.append(UserMessage(content=user_block))
    return messages


def _roster_sources() -> list[SourceRef]:
    """Citation metadata for deterministic living-lab roster answers."""
    roster_rows = living_labs_roster.load_roster()
    return [
        SourceRef(
            label=1,
            chunk_id="roster:living_labs",
            source_path=living_labs_roster.ROSTER_SOURCE_PATH,
            location_type="line",
            location_start=1,
            location_end=len(roster_rows) + 5,
            preview=(
                f"Mission Soil Living Labs Roster (Wave 1 and Wave 2): "
                f"{len(roster_rows)} living labs with country, project, "
                "biogeographical region, land use, host organisation and start date."
            ),
            title="Mission Soil Living Labs Roster (Wave 1 and Wave 2)",
            public_url=None,
            is_public=False,
        ),
        SourceRef(
            label=2,
            chunk_id="roster:atlas",
            source_path=living_labs_roster.ATLAS_SOURCE_PATH,
            location_type="line",
            location_start=1,
            location_end=33,
            preview=(
                "Atlas of the Soil Living Labs and Lighthouses: interactive map "
                "of Mission Soil Living Labs, Lighthouses and Experimental Sites "
                "across Europe."
            ),
            title="Atlas of the Soil Living Labs and Lighthouses",
            public_url=living_labs_roster.ATLAS_URL,
            is_public=True,
        ),
    ]


def answer_question(
    user_message: str,
    top_k: Optional[int] = None,
    history: Optional[Sequence[ChatTurn]] = None,
) -> RAGResult:
    k = int(top_k or cfg.RAG_TOP_K)
    client: Mistral = emb.get_client()

    # Single unified router: picks live redirects, CSV roster tables, clarify
    # options, or RAG + relevant SOILL website pages to pin and link.
    decision = None
    if cfg.ROSTER_INTENT_ENABLED:
        decision = query_router.route_question(client, user_message, history)

    matched_pages: tuple[site_directory.SitePage, ...] = ()
    if decision is not None:
        matched_pages = decision.pages
        if decision.route == query_router.ROUTE_LIVE_REDIRECT and matched_pages:
            return RAGResult(
                answer=site_directory.format_live_redirect_answer(matched_pages[0]),
                sources=[],
                top_k=k,
            )
        if (
            decision.route == query_router.ROUTE_ROSTER_LIST
            and living_labs_roster.load_roster()
        ):
            answer = living_labs_roster.format_roster_answer(**decision.filters())
            return RAGResult(answer=answer, sources=_roster_sources(), top_k=k)
        if decision.route == query_router.ROUTE_CLARIFY:
            return RAGResult(
                answer=query_router.clarify_answer(decision),
                sources=[],
                top_k=k,
            )
    else:
        # Fallback if the router API call fails or is disabled.
        redirect = time_sensitive.match_redirect(user_message)
        if redirect is not None:
            return RAGResult(
                answer=time_sensitive.format_redirect_answer(redirect),
                sources=[],
                top_k=k,
            )
        roster_query = living_labs_roster.parse_roster_query(user_message, history)
        if roster_query is not None and living_labs_roster.load_roster():
            answer = living_labs_roster.format_roster_answer(**roster_query)
            return RAGResult(answer=answer, sources=_roster_sources(), top_k=k)

    search_query = _retrieval_query(user_message, history)
    sources, context_block = retrieve(
        client, search_query, k, pinned_pages=matched_pages
    )
    if not context_block:
        return RAGResult(
            answer=(
                "I do not have any indexed documents to search. Add source files to "
                "SourceDocuments/, then run `uv run soill-process` while connected to "
                "the database."
            ),
            sources=[],
            top_k=k,
        )
    user_block = f"Question: {user_message}\n\nContext:\n{context_block}"
    messages = _build_chat_messages(user_block, history)
    chat = client.chat.complete(
        model=cfg.MISTRAL_CHAT_MODEL,
        messages=messages,  # type: ignore[arg-type]
        temperature=0.2,
    )
    if not chat or not chat.choices:
        return RAGResult(answer="No response from the model.", sources=sources, top_k=k)
    content = chat.choices[0].message.content  # type: ignore[union-attr, index]
    text = _assistant_content_to_str(content)
    is_clarify, clarify_text = parse_clarify(text)
    if is_clarify:
        return RAGResult(
            answer=clarify_text,
            sources=[],
            top_k=k,
            no_answer=False,
        )
    is_no_answer, cleaned = parse_no_answer(text)
    if is_no_answer:
        return RAGResult(
            answer=cleaned,
            sources=[],
            top_k=k,
            no_answer=True,
        )
    if matched_pages:
        cleaned = site_directory.append_official_page_links(cleaned, matched_pages)
    return RAGResult(answer=cleaned, sources=sources, top_k=k)
