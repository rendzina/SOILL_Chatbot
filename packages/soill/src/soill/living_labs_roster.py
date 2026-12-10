"""
Deterministic lookup for Mission Soil Living Labs (Wave 1 and Wave 2).

Reads the structured roster at ``data/living_labs_roster.csv`` and answers
list/table and country, biogeographical-region or project filter queries
directly from the data, without asking the LLM to assemble tables from
fragmented chunks. This prevents missing labs, duplicate rows and country
mislabelling (such as listing an Irish lab under the United Kingdom).

**Created:** 09-12-2026 (UK style).
"""

from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional, Sequence

from . import config as cfg
from .chat_history import ChatTurn

logger = logging.getLogger(__name__)

ROSTER_CSV: Path = cfg.DATA_DIR / "living_labs_roster.csv"
ROSTER_SOURCE_PATH: str = (
    "Mission Soil Living Labs – Wave 1 and Wave 2/SOILL_Living_Labs_Roster.txt"
)
ATLAS_SOURCE_PATH: str = (
    "SOILL website/Network and services/"
    "atlas-mission-soil-living-lab-lighthouse.txt"
)
ATLAS_URL: str = (
    "https://www.soill2030.eu/atlas-mission-soil-living-lab-lighthouse"
)

# Canonical country name -> match patterns (whole-word, case-insensitive).
# Covers every country in the roster plus other European countries users
# commonly ask about so zero-match queries (such as UK) are answered accurately.
_COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "Algeria": (r"\balgeria\b",),
    "Austria": (r"\baustria\b",),
    "Belgium": (r"\bbelgium\b", r"\bbelgian\b"),
    "Bulgaria": (r"\bbulgaria\b", r"\bbulgarian\b"),
    "Croatia": (r"\bcroatia\b", r"\bcroatian\b"),
    "Cyprus": (r"\bcyprus\b", r"\bcypriot\b"),
    "Czechia": (r"\bczechia\b", r"\bczech\s+republic\b", r"\bczech\b"),
    "Denmark": (r"\bdenmark\b", r"\bdanish\b"),
    "Estonia": (r"\bestonia\b", r"\bestonian\b"),
    "Finland": (r"\bfinland\b", r"\bfinnish\b"),
    "France": (r"\bfrance\b", r"\bfrench\b"),
    "Germany": (r"\bgermany\b", r"\bgerman\b"),
    "Greece": (r"\bgreece\b", r"\bgreek\b"),
    "Hungary": (r"\bhungary\b", r"\bhungarian\b"),
    "Iceland": (r"\biceland\b", r"\bicelandic\b"),
    "Ireland": (r"\bireland\b", r"\birish\b"),
    "Israel": (r"\bisrael\b", r"\bisraeli\b"),
    "Italy": (r"\bitaly\b", r"\bitalian\b"),
    "Latvia": (r"\blatvia\b", r"\blatvian\b"),
    "Lithuania": (r"\blithuania\b", r"\blithuanian\b"),
    "Luxembourg": (r"\bluxembourg\b",),
    "Malta": (r"\bmalta\b", r"\bmaltese\b"),
    "Moldavia": (r"\bmoldavia\b", r"\bmoldova\b"),
    "Netherlands": (r"\bnetherlands\b", r"\bdutch\b", r"\bholland\b"),
    "Norway": (r"\bnorway\b", r"\bnorwegian\b"),
    "Poland": (r"\bpoland\b", r"\bpolish\b"),
    "Portugal": (r"\bportugal\b", r"\bportuguese\b"),
    "Romania": (r"\bromania\b", r"\bromanian\b"),
    "Serbia": (r"\bserbia\b", r"\bserbian\b"),
    "Slovakia": (r"\bslovakia\b", r"\bslovak\b"),
    "Slovenia": (r"\bslovenia\b", r"\bslovenian\b"),
    "Spain": (r"\bspain\b", r"\bspanish\b"),
    "Sweden": (r"\bsweden\b", r"\bswedish\b"),
    "Switzerland": (r"\bswitzerland\b", r"\bswiss\b"),
    "Tunisia": (r"\btunisia\b", r"\btunisian\b"),
    "Turkey": (r"\bturkey\b", r"\btürkiye\b", r"\bturkiye\b"),
    "Ukraine": (r"\bukraine\b", r"\bukrainian\b"),
    "United Kingdom": (
        r"\bunited\s+kingdom\b",
        r"\bu\.?k\.?\b",
        r"\bgreat\s+britain\b",
        r"\bbritain\b",
        r"\bbritish\b",
        r"\bengland\b",
        r"\bscotland\b",
        r"\bwales\b",
        r"\bnorthern\s+ireland\b",
    ),
}

_REGIONS: tuple[str, ...] = (
    "Alpine",
    "Atlantic",
    "Boreal",
    "Continental",
    "Mediterranean",
    "Pannonian",
)

_PROJECTS: tuple[str, ...] = (
    "GOV4ALL",
    "GroundWork",
    "iCOSHELLs",
    "LILAS4SOILS",
    "LivingSoiLL",
    "Nemesis",
    "SOILCRATES",
    "TRAILS4SOILS",
    "URSOILL",
)
# Public names for the intent check, which must pick filters from these lists.
REGIONS: tuple[str, ...] = _REGIONS
PROJECTS: tuple[str, ...] = _PROJECTS

_LL_TOPIC = re.compile(r"\b(?:living[\s-]labs?|lls?)\b", re.IGNORECASE)
_LIST_INTENT = re.compile(
    r"\b(?:list|table|show\s+(?:me\s+)?(?:all|the)?|give\s+me\s+(?:a\s+|the\s+)?list|"
    r"which|what\s+(?:are\s+)?(?:the\s+)?(?:all\s+)?)\b",
    re.IGNORECASE,
)
# Exclude thematic/how-to questions that should go to normal RAG.
_NON_LIST_HINTS = re.compile(
    r"\b(?:contact|join|apply|funding|proposal|criteria|eligibility|how\s+do\s+i|"
    r"how\s+to|focus(?:es|ing)?\s+on|olive|vineyard|urban\s+soil|carbon|"
    r"biodiversity|erosion|pollution|challenge|objective|difference|what\s+is|"
    r"methodolog|monitor|evaluat|mentors?|contacts?|coordinators?|helpdesk|"
    r"2026|2027|newer|new\b)\b",
    re.IGNORECASE,
)
_SHORT_FOLLOWUP = re.compile(
    r"^(?:wha?t?\s*(?:t?about|of)|and|how\s+about|for|in)\b",
    re.IGNORECASE,
)
_GIVE_LIST_FOLLOWUP = re.compile(
    r"^(?:give\s+me\s+)?(?:the\s+)?list\b|^(?:show|give)\s+(?:me\s+)?(?:all|the\s+table)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RosterRow:
    name: str
    country: str
    project: str
    region: str
    land_use: str
    host: str
    start_date: str
    objectives: str


@lru_cache(maxsize=1)
def load_roster() -> tuple[RosterRow, ...]:
    """Load the canonical living labs roster from CSV."""
    if not ROSTER_CSV.is_file():
        # Without the file, list questions silently fall back to retrieval.
        # Log once per process so the gap is visible in the server logs.
        logger.error(
            "Living labs roster not found at %s; list questions will use retrieval.",
            ROSTER_CSV,
        )
        return ()
    rows: list[RosterRow] = []
    with ROSTER_CSV.open("r", encoding="utf-8", newline="") as fh:
        for raw in csv.DictReader(fh):
            rows.append(
                RosterRow(
                    name=(raw.get("name") or "").strip(),
                    country=(raw.get("country") or "").strip(),
                    project=(raw.get("project") or "").strip(),
                    region=(raw.get("region") or "").strip(),
                    land_use=(raw.get("land_use") or "").strip(),
                    host=(raw.get("host") or "").strip(),
                    start_date=(raw.get("start_date") or "").strip(),
                    objectives=(raw.get("objectives") or "").strip(),
                )
            )
    return tuple(rows)


def _match_country(text: str) -> Optional[str]:
    """Return canonical country name if one is mentioned in text."""
    # Check "Northern Ireland" before "Ireland".
    if re.search(r"\bnorthern\s+ireland\b", text, re.IGNORECASE):
        return "United Kingdom"
    for country, patterns in _COUNTRY_ALIASES.items():
        if any(re.search(pat, text, re.IGNORECASE) for pat in patterns):
            return country
    return None


def _match_region(text: str) -> Optional[str]:
    for region in _REGIONS:
        if re.search(rf"\b{re.escape(region)}\b", text, re.IGNORECASE):
            return region
    return None


def _match_project(text: str) -> Optional[str]:
    for project in _PROJECTS:
        if re.search(rf"\b{re.escape(project)}\b", text, re.IGNORECASE):
            return project
    return None


def _history_is_living_lab_list(history: Optional[Sequence[ChatTurn]]) -> bool:
    """True if the most recent turn in the thread was listing living labs."""
    if not history:
        return False
    last = history[-1]
    q = last.question or ""
    a = last.answer or ""
    if _LL_TOPIC.search(q) and (_LIST_INTENT.search(q) or _match_country(q)):
        return True
    if "### Mission Soil Living Labs" in a or (
        "Mission Soil Living Labs" in a and "| Name |" in a
    ):
        return True
    return False


def parse_roster_query(
    question: str,
    history: Optional[Sequence[ChatTurn]] = None,
) -> Optional[dict[str, Optional[str]]]:
    """
    If ``question`` asks for a list/table of living labs (optionally filtered
    by country, region or project), return a filter dict. Otherwise return None.
    """
    q = (question or "").strip()
    if not q or _NON_LIST_HINTS.search(q):
        return None

    country = _match_country(q)
    region = _match_region(q)
    project = _match_project(q)

    # Case 1: Explicit living-lab list/filter question.
    if _LL_TOPIC.search(q):
        if _LIST_INTENT.search(q) or country or region or project:
            return {"country": country, "region": region, "project": project}
        return None

    # Case 2: Short follow-up in a living-lab list thread (e.g. "what about UK",
    # "wha tabout france", "give me the list!!").
    if _history_is_living_lab_list(history):
        if _GIVE_LIST_FOLLOWUP.search(q):
            return {"country": country, "region": region, "project": project}
        if (country or region or project) and (
            _SHORT_FOLLOWUP.search(q) or len(q.split()) <= 5
        ):
            return {"country": country, "region": region, "project": project}

    return None


def _filter_rows(
    rows: Sequence[RosterRow],
    *,
    country: Optional[str],
    region: Optional[str],
    project: Optional[str],
) -> list[RosterRow]:
    out = list(rows)
    if country:
        target = country.lower()
        out = [
            r
            for r in out
            if any(part.strip().lower() == target for part in r.country.split(","))
        ]
    if region:
        target = region.lower()
        out = [r for r in out if target in r.region.lower()]
    if project:
        target = project.lower()
        out = [r for r in out if r.project.lower() == target]
    return out


def format_roster_answer(
    *,
    country: Optional[str] = None,
    region: Optional[str] = None,
    project: Optional[str] = None,
) -> str:
    """Build a deterministic Markdown answer (with <<SUGGESTED>> block)."""
    rows = load_roster()
    matched = _filter_rows(rows, country=country, region=region, project=project)

    scope_parts = []
    if project:
        scope_parts.append(f"in the {project} project")
    if country:
        scope_parts.append(f"in {country}")
    if region:
        scope_parts.append(f"in the {region} biogeographical region")
    scope = " ".join(scope_parts)

    heading = (
        f"### Mission Soil Living Labs {scope}"
        if scope
        else f"### Mission Soil Living Labs (Wave 1 and Wave 2 – {len(matched)} Living Labs)"
    )

    lines: list[str] = [heading, ""]

    if not matched:
        if scope:
            lines.append(
                f"No Mission Soil Living Labs {scope} are listed in the current "
                "Wave 1 and Wave 2 roster [1]."
            )
        else:
            lines.append("No Mission Soil Living Labs are listed in the roster [1].")
        lines.append("")
        lines.append(
            "For the most up-to-date interactive map of all Mission Soil Living "
            "Labs, Lighthouses and Experimental Sites (including newer initiatives, "
            "locations and contact details), explore the "
            f"[Atlas of the Soil Living Labs and Lighthouses]({ATLAS_URL}) [2]."
        )
    else:
        if scope:
            lines.append(
                f"**{len(matched)} Mission Soil Living Lab(s) {scope} (Wave 1 and Wave 2):**"
            )
        else:
            lines.append(
                f"**All {len(matched)} Mission Soil Living Labs in the Wave 1 and Wave 2 roster:**"
            )
        lines.append("")
        lines.append(
            "| Name | Country | Project | Biogeographical region | Land use | Host | Start date |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for r in matched:
            cells = [
                r.name,
                r.country,
                r.project,
                r.region,
                r.land_use,
                r.host or "–",
                r.start_date or "–",
            ]
            safe = [c.replace("|", "/") for c in cells]
            lines.append(f"| {' | '.join(safe)} | [1]")
        # Put citation inside the last cell so the table keeps 7 columns.
        fixed_lines = []
        for ln in lines:
            if ln.endswith(" | [1]"):
                ln = ln[:-6] + " [1] |"
            fixed_lines.append(ln)
        lines = fixed_lines
        lines.append("")
        lines.append(
            "For interactive locations, profiles and contact details—as well as any "
            "newer initiatives added after Wave 2—explore the "
            f"[Atlas of the Soil Living Labs and Lighthouses]({ATLAS_URL}) [2]."
        )

    lines.extend(
        [
            "",
            "<<SUGGESTED>>",
            "- Where can I see all the living labs on the map?",
            (
                f"- How can I contact a specific living lab in {country}?"
                if country and matched
                else "- How can I contact a specific Mission Soil Living Lab?"
            ),
            "- What support does SOILL offer to applicants and Living Labs?",
            "<<END>>",
        ]
    )
    return "\n".join(lines)
