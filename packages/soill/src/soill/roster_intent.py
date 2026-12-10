"""
Model-based intent check for living-lab questions the keyword router misses.

The keyword router in ``living_labs_roster`` answers clear list questions
straight from the roster. For other questions, this module asks the chat
model to choose one action:

- ``roster_list``: answer from the roster table (country, region or project
  filters only);
- ``clarify``: offer two or three questions the user could mean;
- ``other``: continue with normal retrieval.

The model never writes roster rows and never invents filter values. Every
country, region and project it returns is checked against the roster's own
values, and anything that does not match is dropped (set to no filter).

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
from .chat_history import ChatTurn

logger = logging.getLogger(__name__)

ACTION_ROSTER_LIST = "roster_list"
ACTION_CLARIFY = "clarify"
ACTION_OTHER = "other"

_MAX_OPTIONS = 3
_MAX_OPTION_CHARS = 160
_MAX_MESSAGE_CHARS = 300
_MAX_PREVIOUS_CHARS = 300


@dataclass(frozen=True)
class RosterIntent:
    """Validated result of the intent check."""

    action: str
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
    """Country names the keyword router knows, plus every roster country, sorted."""
    names: set[str] = set(roster._COUNTRY_ALIASES)
    for row in roster.load_roster():
        for part in row.country.split(","):
            name = part.strip()
            if name:
                names.add(name)
    return tuple(sorted(names))


def _system_prompt() -> str:
    return (
        "You route questions to the SOILL assistant for the EU Mission Soil "
        "Living Labs and Lighthouses programme. Reply with a single JSON object "
        "and no other text. The object has these keys:\n"
        '- "action": one of\n'
        '  - "roster_list": the user wants a list or table of Mission Soil Living '
        "Labs from the roster, optionally filtered by country, biogeographical "
        "region or project. Recognise abbreviations and informal wording.\n"
        '  - "clarify": the question is unclear, ambiguous, or uses typos or '
        "abbreviations you are not sure about, so you cannot tell which of "
        "two or three things the user wants. Never use clarify for maps, "
        "locations or the Atlas, contacts, or questions about one named lab.\n"
        '  - "other": anything else, including what a living lab is, funding, '
        "criteria, contacts, events, news, maps and locations, the work of one "
        "named lab, and any list filtered by a topic, crop, land use, host, or "
        "date.\n"
        '- "country": one value from the country list, or null.\n'
        '- "region": one value from the region list, or null.\n'
        '- "project": one value from the project list, or null.\n'
        '- "message": for "clarify" only, one short sentence saying you are not '
        "quite sure what they mean. Otherwise an empty string.\n"
        '- "options": for "clarify" only, up to three close potential questions '
        "the user might have meant. Otherwise an empty list.\n"
        "Write \"message\" and \"options\" in the same language as the user's "
        "question (English for English questions).\n"
        "A roster_list answer can filter only by country, region and project. "
        "If the user filters by anything else, use \"other\". "
        "Use only values from the lists; if the question names none, use null.\n"
        f"Countries: {', '.join(allowed_countries())}\n"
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
    """Return the allowed value that ``value`` names, or None."""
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
    # Accept common forms such as "UK" or "Greek" via the roster's aliases.
    if isinstance(value, str) and value.strip():
        matched = roster._match_country(value)
        if matched in allowed_countries():
            return matched
    return None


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


def validate(data: Any) -> Optional[RosterIntent]:
    """Turn the model's JSON into a checked ``RosterIntent``, or None."""
    if not isinstance(data, dict):
        return None
    action = str(data.get("action") or "").strip().lower()
    if action == ACTION_OTHER:
        return RosterIntent(action=ACTION_OTHER)
    if action == ACTION_ROSTER_LIST:
        return RosterIntent(
            action=ACTION_ROSTER_LIST,
            country=_country(data.get("country")),
            region=_canonical(data.get("region"), roster.REGIONS),
            project=_canonical(data.get("project"), roster.PROJECTS),
        )
    if action == ACTION_CLARIFY:
        message = " ".join(str(data.get("message") or "").split())
        options = _clean_options(data.get("options"))
        if not message or not options:
            # A clarification without a message or options is not usable.
            return RosterIntent(action=ACTION_OTHER)
        return RosterIntent(
            action=ACTION_CLARIFY,
            message=message[:_MAX_MESSAGE_CHARS],
            options=options,
        )
    return None


def classify(
    client: Mistral,
    question: str,
    history: Optional[Sequence[ChatTurn]] = None,
) -> Optional[RosterIntent]:
    """
    Ask the chat model for the intent of ``question``.

    Returns None when the check fails or the reply is unusable, so the caller
    falls back to normal retrieval.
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
        intent = validate(json.loads(_content_to_str(content)))
    except Exception:
        logger.warning("Roster intent check failed; using retrieval.", exc_info=True)
        return None
    if intent is None:
        logger.warning("Roster intent reply was not usable; using retrieval.")
        return None
    logger.info("Roster intent: %s", intent.action)
    return intent


def clarify_answer(intent: RosterIntent) -> str:
    """Markdown answer with the clarifying options in the <<SUGGESTED>> block."""
    message = intent.message.strip()
    if "reword" not in message.lower() and "rephrase" not in message.lower():
        message = (
            f"{message} Pick one of the options below, or reword your "
            "question if none of them match."
        )
    lines = [message, "", "<<SUGGESTED>>"]
    lines.extend(f"- {option}" for option in intent.options)
    lines.append("<<END>>")
    return "\n".join(lines)
