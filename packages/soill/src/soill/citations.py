"""
Parse numeric citation markers from RAG assistant answers.

**Created:** 07-06-2026 (UK style).
"""

from __future__ import annotations

import re
from typing import Iterable

from .rag import SourceRef

_SUGGESTED_BLOCK = re.compile(
    r"<<SUGGESTED>>\s*(.*?)\s*<<END>>\s*$",
    re.DOTALL | re.IGNORECASE,
)
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
# A bare URL that is not already inside a Markdown link's brackets.
_BARE_URL = re.compile(r"(?<![(\w/])(https?://[^\s<>\"')\]]+)")
_TRAILING_PUNCTUATION = ".,;:!?"


def find_urls(text: str) -> list[str]:
    """Every http(s) address written in the text (Markdown or bare)."""
    urls = [m.group(2) for m in _MARKDOWN_LINK.finditer(text or "")]
    urls += [m.group(1) for m in _BARE_URL.finditer(text or "")]
    return urls


def _url_key(url: str) -> str:
    """Comparison form: no trailing punctuation or slash."""
    return url.strip().rstrip(_TRAILING_PUNCTUATION).rstrip("/")


def enforce_allowed_links(
    answer: str,
    allowed: Iterable[str],
) -> tuple[str, list[str]]:
    """
    Remove any web address that is not in the allowed set.

    A disallowed Markdown link keeps its label; a disallowed bare address is
    removed. Returns the cleaned answer and the addresses that were removed.
    """
    allowed_keys = {_url_key(u) for u in allowed if u}
    removed: list[str] = []

    def replace_markdown(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2)
        if _url_key(url) in allowed_keys:
            return match.group(0)
        removed.append(url)
        return label

    def replace_bare(match: re.Match[str]) -> str:
        url = match.group(1)
        core = url.rstrip(_TRAILING_PUNCTUATION)
        tail = url[len(core):]
        if _url_key(core) in allowed_keys:
            return url
        removed.append(core)
        return tail

    cleaned = _MARKDOWN_LINK.sub(replace_markdown, answer or "")
    cleaned = _BARE_URL.sub(replace_bare, cleaned)
    return cleaned, removed


def split_suggested_questions(answer: str) -> tuple[str, list[str]]:
    """
    Separate the main answer from an optional <<SUGGESTED>>…<<END>> block.
    Returns at most three follow-up questions for the UI.
    """
    text = (answer or "").strip()
    if not text:
        return "", []

    match = _SUGGESTED_BLOCK.search(text)
    if not match:
        return text, []

    main_answer = text[: match.start()].strip()
    block = match.group(1).strip()
    questions: list[str] = []

    for line in block.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        if cleaned.startswith("- "):
            cleaned = cleaned[2:].strip()
        elif cleaned.startswith("* "):
            cleaned = cleaned[2:].strip()
        else:
            cleaned = re.sub(r"^\d+\.\s+", "", cleaned)
        if cleaned:
            questions.append(cleaned)

    return main_answer, questions[:3]


def sources_cited_in_answer(answer: str, sources: list[SourceRef]) -> list[SourceRef]:
    """
    Keep only context labels that appear as numeric citations in the answer
    (e.g. [1], [2, 3]). Matches how the model is instructed to cite in SYSTEM_RAG.
    """
    if not sources:
        return []
    max_label = max(s.label for s in sources)
    cited: set[int] = set()
    for m in re.finditer(r"\[([^\]]+)\]", answer or ""):
        for part in m.group(1).split(","):
            p = part.strip()
            if p.isdigit():
                n = int(p)
                if 1 <= n <= max_label:
                    cited.add(n)
    by_label = {s.label: s for s in sources}
    return [by_label[i] for i in sorted(cited) if i in by_label]
