"""
Unified model-based query router for the SOILL assistant.

Replaces separate regex layers (time-sensitive redirects, Atlas map detection,
and roster keyword routing) with a single fast structured call. On each user
question it chooses:

- ``live_redirect``: direct answer pointing to a pure live SOILL page
  (events, news, newsletters, video);
- ``roster_list``: deterministic table from ``data/living_labs_roster.csv``
  (filtered only by validated country, region or project);
- ``clarify``: ask a clarifying question with up to three close options and
  an invitation to reword if none match;
- ``rag``: normal retrieval, optionally pinning 1–2 matched SOILL website
  pages from ``site_directory`` and deterministically surfacing their links.

Every returned page key, country, region and project is validated against
known canonical lists; anything unknown is dropped.

**Created:** 10-12-2026 (UK style).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Optional

from mistralai import Mistral
from mistralai.models import SystemMessage, UserMessage

from . import config as cfg
from . import living_labs_roster as roster
from . import site_directory as sd
from .chat_history import ChatTurn

logger = logging.getLogger(__name__)

ROUTE_LIVE_REDIRECT = "live_redirect"
ROUTE_ROSTER_LIST = "roster_list"
ROUTE_CLARIFY = "clarify"
ROUTE_RAG = "rag"

_MAX_PAGES = 2
_MAX_OPTIONS = 3
_MAX_OPTION_CHARS = 160
_MAX_MESSAGE_CHARS = 300
_MAX_PREVIOUS_CHARS = 300


@dataclass(frozen=True)
class RouteDecision:
    """Validated output of the unified query router."""

    route: str
    pages: tuple[sd.SitePage, ...] = ()
    country: Optional[str] = None
    region: Optional[str] = None
    project: Optional[str] = None
    message: str = ""
    options: tuple[str, ...] = ()

    def filters(self) -> dict[str, Optional[str]]:
        return {
            "country": self.country,
            "region": self.region,
            "project": self.project,
        }


def allowed_countries() -> tuple[str, ...]:
    """Country names the roster router knows, plus every roster country, sorted."""
    names: set[str] = set(roster._COUNTRY_ALIASES)
    for row in roster.load_roster():
        for part in row.country.split(","):
            name = part.strip()
            if name:
                names.add(name)
    return tuple(sorted(names))


def _system_prompt() -> str:
    return (
        "You route user questions for the SOILL public assistant (EU Mission "
        "Soil Living Labs and Lighthouses). Reply with a single JSON object and "
        "no other text. Keys:\n"
        '- "route": one of:\n'
        '  - "live_redirect": ONLY when the user asks directly for one of the '
        "pure live_redirect pages (events, news, newsletters, video).\n"
        '  - "roster_list": the user wants a list or table of Mission Soil '
        "Living Labs from the roster, optionally filtered by country, "
        "biogeographical region or project. Recognise abbreviations (LL, SHLL, "
        "etc.) and informal wording. If the user filters by a topic, crop, "
        'land use, host or date, use "rag" instead.\n'
        '  - "clarify": the question is unclear, ambiguous, or has typos or '
        "unfamiliar abbreviations so you cannot tell which of two or three "
        "things the user wants. Never use clarify for clear questions.\n"
        '  - "rag": all other questions (including funding opportunities, '
        "matchmaking, publications, mentors, helpdesk, Atlas/map, working "
        "groups, network, what a living lab is, criteria, and topic-filtered "
        "living lab questions).\n"
        '- "pages": list of 0 to 2 matching page keys from the SOILL website '
        "directory below. Always include the most relevant page key(s) whenever "
        "a question relates to one of those topics (for example [\"funding\"] "
        "for any funding or call topic question, [\"mentors\"] for mentor "
        "questions, [\"atlas\"] for map/location questions, [\"helpdesk\"] for "
        "helpdesk questions). Use [] if no directory page clearly applies.\n"
        '- "country": one value from Countries (for roster_list only), or null.\n'
        '- "region": one value from Regions (for roster_list only), or null.\n'
        '- "project": one value from Projects (for roster_list only), or null.\n'
        '- "message": for "clarify" only, one short sentence in the user\'s '
        "language saying you are not quite sure what they mean. Otherwise \"\".\n"
        '- "options": for "clarify" only, up to three close potential questions '
        "in the user's language. Otherwise [].\n"
        "\nSOILL website directory:\n"
        f"{sd.directory_prompt_lines()}\n"
        f"\nCountries: {', '.join(allowed_countries())}\n"
        f"Regions: {', '.join(roster.REGIONS)}\n"
        f"Projects: {', '.join(roster.PROJECTS)}\n"
    )


def _content_to_str(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for part in content:
        text = getattr(part, "text", None)
        if text:
            parts.append(text)
    return "".join(parts)


def _user_block(question: str, history: Optional[Sequence[ChatTurn]]) -> str:
    lines: list[str] = []
    if history:
        previous = (history[-1].question or "").strip()[:_MAX_PREVIOUS_CHARS]
        if previous:
            lines.append(f"Previous question: {previous}")
    lines.append(f"Question: {question.strip()}")
    return "\n".join(lines)


def _canonical(value: Any, allowed: Sequence[str]) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    for option in allowed:
        if option.lower() == text.lower():
            return option
    return None


def _country(value: Any) -> Optional[str]:
    exact = _canonical(value, allowed_countries())
    if exact:
        return exact
    if isinstance(value, str) and value.strip():
        matched = roster._match_country(value)
        if matched in allowed_countries():
            return matched
    return None


def _clean_pages(value: Any) -> tuple[sd.SitePage, ...]:
    if not isinstance(value, list):
        return ()
    out: list[sd.SitePage] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        key = item.strip().lower()
        page = sd.PAGE_BY_KEY.get(key)
        if page and page.key not in seen:
            seen.add(page.key)
            out.append(page)
        if len(out) == _MAX_PAGES:
            break
    return tuple(out)


def _clean_options(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        text = " ".join(item.split())[:_MAX_OPTION_CHARS].strip()
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) == _MAX_OPTIONS:
            break
    return tuple(cleaned)


def validate(data: Any) -> Optional[RouteDecision]:
    """Convert raw router JSON into a validated ``RouteDecision``, or None."""
    if not isinstance(data, dict):
        return None
    route = str(data.get("route") or "").strip().lower()
    pages = _clean_pages(data.get("pages"))

    if route == ROUTE_LIVE_REDIRECT:
        live_pages = tuple(p for p in pages if p.kind == sd.KIND_LIVE_REDIRECT)
        if live_pages:
            return RouteDecision(route=ROUTE_LIVE_REDIRECT, pages=live_pages)
        # If the model picked a hybrid/reference page (like funding), answer via
        # RAG while pinning the official page link.
        return RouteDecision(route=ROUTE_RAG, pages=pages)

    if route == ROUTE_ROSTER_LIST:
        return RouteDecision(
            route=ROUTE_ROSTER_LIST,
            pages=pages,
            country=_country(data.get("country")),
            region=_canonical(data.get("region"), roster.REGIONS),
            project=_canonical(data.get("project"), roster.PROJECTS),
        )

    if route == ROUTE_CLARIFY:
        message = " ".join(str(data.get("message") or "").split())
        options = _clean_options(data.get("options"))
        if not message or not options:
            return RouteDecision(route=ROUTE_RAG, pages=pages)
        return RouteDecision(
            route=ROUTE_CLARIFY,
            pages=pages,
            message=message[:_MAX_MESSAGE_CHARS],
            options=options,
        )

    if route == ROUTE_RAG:
        return RouteDecision(route=ROUTE_RAG, pages=pages)

    return None


def route_question(
    client: Mistral,
    question: str,
    history: Optional[Sequence[ChatTurn]] = None,
) -> Optional[RouteDecision]:
    """
    Classify ``question`` using the unified router.

    Returns None on API/parsing failure so the caller can fall back to the
    legacy regex routers and standard retrieval.
    """
    try:
        response = client.chat.complete(
            model=cfg.MISTRAL_CHAT_MODEL,
            messages=[
                SystemMessage(content=_system_prompt()),
                UserMessage(content=_user_block(question, history)),
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            max_tokens=300,
        )
        content = response.choices[0].message.content  # type: ignore[union-attr, index]
        decision = validate(json.loads(_content_to_str(content)))
    except Exception:
        logger.warning("Unified query router failed; using fallback.", exc_info=True)
        return None
    if decision is None:
        logger.warning("Unified query router reply was not usable; using fallback.")
        return None
    logger.info(
        "Route decision: %s (pages=%s)",
        decision.route,
        [p.key for p in decision.pages],
    )
    return decision


def clarify_answer(decision: RouteDecision) -> str:
    """Markdown answer with the clarifying options in the <<SUGGESTED>> block."""
    message = decision.message.strip()
    if "reword" not in message.lower() and "rephrase" not in message.lower():
        message = (
            f"{message} Pick one of the options below, or reword your "
            "question if none of them match."
        )
    lines = [message, "", "<<SUGGESTED>>"]
    lines.extend(f"- {option}" for option in decision.options)
    lines.append("<<END>>")
    return "\n".join(lines)
