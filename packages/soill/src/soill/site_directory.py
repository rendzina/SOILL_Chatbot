"""
Canonical directory of core SOILL website pages (https://www.soill2030.eu/).

Single source of truth used by the unified query router to:
- recognise when a question maps to a dedicated SOILL website page;
- redirect pure live/time-sensitive queries (events, news, newsletters, video)
  straight to the live page;
- pin the matching reference page's chunks into retrieval so website pages are
  not drowned out by long PDFs; and
- deterministically surface the official page link in the answer.

**Created:** 10-12-2026 (UK style).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


KIND_LIVE_REDIRECT = "live_redirect"
KIND_LIVE_HYBRID = "live_hybrid"
KIND_REFERENCE = "reference"


@dataclass(frozen=True)
class SitePage:
    key: str
    title: str
    url: str
    summary: str
    kind: str  # live_redirect | live_hybrid | reference
    source_path: Optional[str] = None


PAGES: tuple[SitePage, ...] = (
    # --- Pure live / time-sensitive pages (not ingested into Postgres) ---
    SitePage(
        key="events",
        title="SOILL Events",
        url="https://www.soill2030.eu/events",
        summary="Upcoming or past SOILL events, webinars, info days, bootcamps and meetings.",
        kind=KIND_LIVE_REDIRECT,
    ),
    SitePage(
        key="news",
        title="SOILL News",
        url="https://www.soill2030.eu/news",
        summary="Recent SOILL news, announcements and articles.",
        kind=KIND_LIVE_REDIRECT,
    ),
    SitePage(
        key="newsletters",
        title="SOILL Newsletters",
        url="https://www.soill2030.eu/newsletters",
        summary="SOILL newsletters and how to subscribe.",
        kind=KIND_LIVE_REDIRECT,
    ),
    SitePage(
        key="video",
        title="SOILL Video Gallery",
        url="https://www.soill2030.eu/video",
        summary="SOILL videos and event or webinar recordings.",
        kind=KIND_LIVE_REDIRECT,
    ),
    # --- Live hybrid pages (answer from KB + always pin the live page link) ---
    SitePage(
        key="funding",
        title="Mission Soil Call Topics for Living Labs",
        url="https://www.soill2030.eu/mission-soil-call-topics-living-labs",
        summary=(
            "Mission Soil funding opportunities, Horizon Europe call topics, "
            "open or upcoming funding calls, budgets and deadlines for Living Labs."
        ),
        kind=KIND_LIVE_HYBRID,
    ),
    SitePage(
        key="matchmaking",
        title="Matchmaking Opportunities",
        url="https://www.soill2030.eu/matchmaking-opportunities",
        summary="Matchmaking and partner-search events or tools for applicants.",
        kind=KIND_LIVE_HYBRID,
    ),
    SitePage(
        key="publications",
        title="SOILL Publications",
        url="https://www.soill2030.eu/publications",
        summary="Latest SOILL publications, deliverables, slides and reports.",
        kind=KIND_LIVE_HYBRID,
    ),
    # --- Reference pages (ingested into Postgres; chunks pinned when matched) ---
    SitePage(
        key="atlas",
        title="Atlas of the Soil Living Labs and Lighthouses",
        url="https://www.soill2030.eu/atlas-mission-soil-living-lab-lighthouse",
        summary=(
            "Interactive map and Atlas showing locations and profiles of Mission "
            "Soil Living Labs, Lighthouses and experimental sites."
        ),
        kind=KIND_REFERENCE,
        source_path=(
            "SOILL website/Network and services/"
            "atlas-mission-soil-living-lab-lighthouse.txt"
        ),
    ),
    SitePage(
        key="map_initiatives",
        title="Map of Soil Health Initiatives",
        url="https://www.soill2030.eu/map-soil-health-initiatives",
        summary="Map of broader European soil health initiatives beyond Wave 1–2 Living Labs.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Network and services/map-soil-health-initiatives.txt",
    ),
    SitePage(
        key="mentors",
        title="SOILL Mentors",
        url="https://www.soill2030.eu/mentors",
        summary="List of SOILL mentors by country and how to get mentorship support.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Support for applicants/mentors.txt",
    ),
    SitePage(
        key="become_mentor",
        title="Become a SOILL Mentor",
        url="https://www.soill2030.eu/become-soill-mentor",
        summary="How to apply or register to become a SOILL mentor.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Support for applicants/become-soill-mentor.txt",
    ),
    SitePage(
        key="for_applicants",
        title="Support for Applicants",
        url="https://www.soill2030.eu/for-applicants",
        summary="Overview of SOILL support services for Mission Soil Living Lab applicants.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Support for applicants/for-applicants.txt",
    ),
    SitePage(
        key="pathway",
        title="Pathway to a Competitive Proposal",
        url="https://www.soill2030.eu/pathway-competitive-proposal",
        summary="Step-by-step guidance on preparing a competitive Mission Soil Living Lab proposal.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Support for applicants/pathway-competitive-proposal.txt",
    ),
    SitePage(
        key="factsheets",
        title="SOILL Factsheets",
        url="https://www.soill2030.eu/factsheets",
        summary="Downloadable SOILL factsheets on Living Labs, Lighthouses and proposals.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Support for applicants/factsheets.txt",
    ),
    SitePage(
        key="helpdesk",
        title="SOILL Helpdesk",
        url="https://www.soill2030.eu/helpdesk",
        summary="How the SOILL Helpdesk works and how to submit a support question.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/SOILL Hub and Helpdesk/helpdesk.txt",
    ),
    SitePage(
        key="soillhub",
        title="The SOILL Hub",
        url="https://www.soill2030.eu/soillhub",
        summary="Overview of the SOILL Hub online platform, community and registration.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/SOILL Hub and Helpdesk/soillhub.txt",
    ),
    SitePage(
        key="service_offer",
        title="Support Services for Living Labs and Lighthouses",
        url="https://www.soill2030.eu/service-offer-soil-living-lab-lighthouse",
        summary="Services SOILL provides to funded and operating Living Labs and Lighthouses.",
        kind=KIND_REFERENCE,
        source_path=(
            "SOILL website/Network and services/"
            "service-offer-soil-living-lab-lighthouse.txt"
        ),
    ),
    SitePage(
        key="join_network",
        title="Join the SOILL Network",
        url="https://www.soill2030.eu/join-network",
        summary="How organisations or initiatives can join the SOILL network.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Network and services/join-network.txt",
    ),
    SitePage(
        key="collaborate",
        title="Collaborate with SOILL",
        url="https://www.soill2030.eu/collaborate",
        summary="Ways to collaborate and build synergies with SOILL.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Network and services/collaborate.txt",
    ),
    SitePage(
        key="working_groups",
        title="SOILL Working Groups",
        url="https://www.soill2030.eu/soill-working-groups",
        summary="SOILL Working Groups, their themes and how to participate.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Network and services/soill-working-groups.txt",
    ),
    SitePage(
        key="resources",
        title="SOILL Resources",
        url="https://www.soill2030.eu/soill-resources",
        summary="Central hub of SOILL resources, tools, guides and materials.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/Resources/soill-resources.txt",
    ),
    SitePage(
        key="about_us",
        title="About SOILL",
        url="https://www.soill2030.eu/about-us",
        summary="What the SOILL project is, its goals and role in Mission Soil.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/About SOILL/about-us.txt",
    ),
    SitePage(
        key="about_mission_soil",
        title="About Mission Soil",
        url="https://www.soill2030.eu/about-mission-soil",
        summary="Overview of the EU Mission 'A Soil Deal for Europe' and its objectives.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/About SOILL/about-mission-soil.txt",
    ),
    SitePage(
        key="partners",
        title="SOILL Partners",
        url="https://www.soill2030.eu/about/partners",
        summary="Consortium partners behind the SOILL project.",
        kind=KIND_REFERENCE,
        source_path="SOILL website/About SOILL/partners.txt",
    ),
)

PAGE_BY_KEY: dict[str, SitePage] = {p.key: p for p in PAGES}


def all_urls() -> frozenset[str]:
    """Every canonical SOILL website URL in the directory."""
    return frozenset(p.url for p in PAGES)


def directory_prompt_lines() -> str:
    """Compact bullet list of pages for the unified query router."""
    return "\n".join(f"- {p.key} ({p.kind}): {p.summary}" for p in PAGES)


def format_live_redirect_answer(page: SitePage) -> str:
    """Deterministic Markdown answer for a pure live/time-sensitive page."""
    if page.key == "events":
        body = (
            "### SOILL Events\n\n"
            "Event schedules are updated regularly, so the chatbot does not list "
            "individual dates. You can see all upcoming and recent events "
            "(including webinars, info days and bootcamps) on the official page: "
            f"[{page.title}]({page.url})"
        )
    else:
        body = (
            f"### {page.title}\n\n"
            "This information is updated regularly on the SOILL website. "
            f"Visit the official page here: [{page.title}]({page.url})"
        )

    return (
        f"{body}\n\n"
        "<<SUGGESTED>>\n"
        "- Where can I see all the living labs on the map?\n"
        "- What support does SOILL offer to applicants and Living Labs?\n"
        "- What is the SOILL Helpdesk and how can it support my project?\n"
        "<<END>>"
    )


def append_official_page_links(answer: str, pages: tuple[SitePage, ...]) -> str:
    """
    Deterministically include official SOILL website links for matched pages
    that are not already linked in ``answer``.

    Inserts the block right before ``<<SUGGESTED>>`` (if present) so follow-up
    parsing stays intact.
    """
    missing = [p for p in pages if p.url not in answer]
    if not missing:
        return answer

    live_missing = [p for p in missing if p.kind in (KIND_LIVE_HYBRID, KIND_LIVE_REDIRECT)]
    ref_missing = [p for p in missing if p.kind == KIND_REFERENCE]

    block_lines: list[str] = []
    if live_missing:
        block_lines.append("**Official live SOILL page(s) (updated regularly):**")
        for p in live_missing:
            block_lines.append(f"- [{p.title}]({p.url})")
    if ref_missing:
        if block_lines:
            block_lines.append("")
        block_lines.append("**Relevant SOILL website page(s):**")
        for p in ref_missing:
            block_lines.append(f"- [{p.title}]({p.url})")

    block = "\n".join(block_lines)
    marker = "<<SUGGESTED>>"
    idx = answer.find(marker)
    if idx != -1:
        before = answer[:idx].rstrip()
        after = answer[idx:]
        return f"{before}\n\n{block}\n\n{after}"
    return f"{answer.rstrip()}\n\n{block}"
