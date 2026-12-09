"""
Time-sensitive SOILL website pages that the chatbot must NOT answer from the
knowledge base. For these topics the assistant points the user to the live page.

Edit REDIRECTS when the website structure changes. The same list is written to
data/kb_register.csv (status "redirect") by `uv run soill-kb-register`, so the
register shows every page the bot redirects to.

**Created:** 09-12-2026 (UK style).
"""

from __future__ import annotations

from dataclasses import dataclass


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
