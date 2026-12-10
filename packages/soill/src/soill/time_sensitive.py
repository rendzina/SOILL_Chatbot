"""
Time-sensitive SOILL website pages that the chatbot must NOT answer from the
knowledge base. For these topics the assistant points the user to the live page.

Edit REDIRECTS when the website structure changes. The same list is written to
data/kb_register.csv (status "redirect") by `uv run soill-kb-register`, so the
register shows every page the bot redirects to.

**Created:** 09-12-2026 (UK style).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Redirect:
    key: str
    label: str  # what the user is asking about
    url: str
    title: str  # register title


REDIRECTS: tuple[Redirect, ...] = (
    Redirect("events", "upcoming or past events, webinars, info days, bootcamps or meetings",
             "https://www.soill2030.eu/events", "SOILL website – Events"),
    Redirect("news", "recent news, announcements or articles",
             "https://www.soill2030.eu/news", "SOILL website – News"),
    Redirect("funding", "currently open or upcoming Mission Soil funding calls, topics, budgets, "
             "opening dates or deadlines",
             "https://www.soill2030.eu/mission-soil-call-topics-living-labs",
             "SOILL website – Mission Soil topics funding Soil Living Labs"),
    Redirect("matchmaking", "current matchmaking or partner-search events for applicants",
             "https://www.soill2030.eu/matchmaking-opportunities",
             "SOILL website – Matchmaking opportunities"),
    Redirect("publications", "the latest SOILL publications, slides or factsheet releases",
             "https://www.soill2030.eu/publications", "SOILL website – Publications"),
    Redirect("video", "SOILL videos and event recordings",
             "https://www.soill2030.eu/video", "SOILL website – Video gallery"),
    Redirect("newsletters", "SOILL newsletters or how to subscribe",
             "https://www.soill2030.eu/newsletters", "SOILL website – Newsletters"),
)

_REDIRECT_BY_KEY: dict[str, Redirect] = {r.key: r for r in REDIRECTS}

# Deterministic patterns for direct time-sensitive queries so the bot always
# points to the live page instead of replying "I do not have enough information".
_DIRECT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "events",
        re.compile(
            r"\b(?:upcoming|future|next|recent|latest|past|current|any|scheduled)\s+"
            r"(?:soill\s+|mission\s+soil\s+)?(?:events?|webinars?|info\s*days?|"
            r"bootcamps?|workshops?|conferences?|meetings?)\b"
            r"|\b(?:events?\s+calendar|soill\s+events?|when\s+is\s+the\s+next\s+"
            r"(?:event|webinar|info\s*day|bootcamp))\b",
            re.IGNORECASE,
        ),
    ),
    (
        # Event word and recency word anywhere in the question, for example
        # "where to get the lates events on SOILL" or "what events recent are available".
        "events",
        re.compile(
            r"^(?=.*\b(?:events?|webinars?|info\s*days?|bootcamps?)\b)"
            r"(?=.*\b(?:upcoming|future|next|recent|latest|lates|last|past|current|"
            r"scheduled|coming|forthcoming|planned|available|newest)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "news",
        re.compile(
            r"\b(?:latest|recent|current|upcoming|any)\s+(?:soill\s+)?(?:news|announcements?)\b"
            r"|\bsoill\s+news\b",
            re.IGNORECASE,
        ),
    ),
    (
        "newsletters",
        re.compile(
            r"\bnewsletters?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "video",
        re.compile(
            r"\b(?:soill\s+videos?|video\s+gallery|event\s+recordings?|webinar\s+recordings?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "matchmaking",
        re.compile(
            r"\b(?:upcoming|current|next|latest|any)\s+matchmaking\b"
            r"|\bmatchmaking\s+(?:events?|opportunities)\b",
            re.IGNORECASE,
        ),
    ),
)


def match_redirect(question: str) -> Optional[Redirect]:
    """Return the matching live-page Redirect for a direct time-sensitive query."""
    q = (question or "").strip()
    if not q:
        return None
    for key, pattern in _DIRECT_PATTERNS:
        if pattern.search(q):
            return _REDIRECT_BY_KEY[key]
    return None


def format_redirect_answer(redirect: Redirect) -> str:
    """Deterministic Markdown answer pointing to the live SOILL page."""
    if redirect.key == "events":
        body = (
            "### SOILL Events\n\n"
            "Event schedules are updated regularly, so the chatbot does not list "
            "individual dates. The most recent and upcoming events (including "
            "webinars, info days and bootcamps) are listed here: "
            f"[{redirect.url}]({redirect.url})"
        )
    else:
        body = (
            f"### {redirect.title}\n\n"
            "This information is updated regularly on the SOILL website. "
            f"You can find the most recent {redirect.label} here: "
            f"[{redirect.url}]({redirect.url})"
        )

    return (
        f"{body}\n\n"
        "<<SUGGESTED>>\n"
        "- Where can I see all the living labs on the map?\n"
        "- What support does SOILL offer to applicants and Living Labs?\n"
        "- What is the SOILL Helpdesk and how can it support my project?\n"
        "<<END>>"
    )


def redirect_urls() -> frozenset[str]:
    """Live page addresses the assistant may give for time-sensitive topics."""
    return frozenset(r.url for r in REDIRECTS)


def prompt_block() -> str:
    """Instruction text appended to the RAG system prompt."""
    lines = [
        "TIME-SENSITIVE TOPICS (this rule overrides 'answer only from context'): "
        "some information changes too often to answer from the knowledge base. "
        "If the user asks about any of the topics below, do NOT give dates, deadlines, "
        "budgets, event names, or news items, even if they appear in the context "
        "(they may be out of date). Instead reply briefly that this information is "
        "updated regularly and give the matching link(s) as Markdown links:",
    ]
    for r in REDIRECTS:
        lines.append(f"- {r.label}: {r.url}")
    lines.append(
        "You may still explain stable, general points from the context (for example "
        "how SOILL supports applicants, or what the Helpdesk is), with citations, and "
        "then add the link. For these redirect-only answers, no citation markers are needed."
    )
    return "\n".join(lines)
