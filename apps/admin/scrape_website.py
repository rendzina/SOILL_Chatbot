#!/usr/bin/env python3
"""
Scrape the public SOILL website (www.soill2030.eu) into SourceDocuments as .txt files.

Each kept page becomes one UTF-8 text file under
SourceDocuments/SOILL website/<section>/<slug>.txt with a short header
(Title / URL / Section). The header holds no retrieval date, so a file's
SHA-256 only changes when the page content changes; `soill-process` then
re-embeds just the pages that really changed.

Time-sensitive pages (events, news, funding topics, matchmaking, videos,
newsletters, publications list) are NOT written. The chatbot sends users to
those pages instead (see soill/time_sensitive.py).

Usage (run on a machine with normal internet access, e.g. your laptop):

  uv run soill-scrape-web                 # crawl live site, write/refresh .txt files
  uv run soill-scrape-web --dry-run       # crawl and report, write nothing
  uv run soill-scrape-web --from-json snapshot.json   # build from a saved snapshot
                                                     # (list of {u, t, x} records)

Then run `uv run soill-kb-register` to update KB IDs, versions and the
source catalogue, and `uv run soill-process` to ingest.

**Created:** 09-12-2026 (UK style).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

from soill import config as cfg

SITE = "https://www.soill2030.eu"
WEB_ROOT_NAME = "SOILL website"
REPORT_PATH = cfg.DATA_DIR / "website_scrape_report.json"
USER_AGENT = "SOILL-Chatbot-KB-Scraper/1.0 (Cranfield University; SOILL Task 6.3)"

# Pages whose content changes often: never ingested, the bot redirects instead.
DYNAMIC_PATTERN = re.compile(
    r"^/(events|news|video|newsletters|publications|"
    r"mission-soil-call-topics-living-labs|matchmaking-opportunities)(/|$)"
)
# Pages that are never useful as knowledge.
SKIP_PATTERN = re.compile(
    r"^/(form|taxonomy|node|user|admin|search|privacy-policy|contact-us|synergies$)"
)
# Section headings removed from kept pages (teasers of dynamic content).
STRIP_SECTIONS = re.compile(
    r"^(Upcoming Events|Latest News|Past events|Related (news|events)|"
    r"Get the latest from SOILL)",
    re.IGNORECASE,
)
BINARY_EXT = re.compile(r"\.(pdf|jpe?g|png|svg|gif|zip|docx?|xlsx?|pptx?|mp4)$", re.I)

# path prefix -> section folder (first match wins)
SECTIONS: list[tuple[str, str]] = [
    ("/synergies/", "Synergies"),
    ("/soillhub", "SOILL Hub and Helpdesk"),
    ("/helpdesk", "SOILL Hub and Helpdesk"),
    ("/for-applicants", "Support for applicants"),
    ("/pathway-competitive-proposal", "Support for applicants"),
    ("/mentors", "Support for applicants"),
    ("/become-soill-mentor", "Support for applicants"),
    ("/factsheets", "Support for applicants"),
    ("/join-network", "Network and services"),
    ("/service-offer", "Network and services"),
    ("/soill-working-groups", "Network and services"),
    ("/collaborate", "Network and services"),
    ("/atlas", "Network and services"),
    ("/map-soil-health-initiatives", "Network and services"),
    ("/soill-resources", "Resources"),
]
DEFAULT_SECTION = "About SOILL"

# Pages whose content is only logos; text supplied here instead.
MANUAL_TEXT: dict[str, str] = {
    "/about/partners": (
        "# SOILL-Stepup consortium partners\n"
        "The SOILL website lists the following partner organisations "
        "(shown as logos on the page).\n"
        "Coordinator: European Network of Living Labs (ENoLL).\n"
        "Partners:\n"
        + "\n".join(
            "- " + p
            for p in [
                "Climate-KIC", "ERRIN", "Trust-IT Services", "LGI Sustainable Innovation",
                "CIHEAM Bari", "ÖMKi (Hungarian Research Institute of Organic Agriculture)",
                "ILVO", "European Landowners' Organization", "IFOAM Organics Europe",
                "BioSense Institute", "Krakow Technology Park",
                "Aristotle University of Thessaloniki (AUTH)", "Deltares", "CREA",
                "Lancaster University", "Cranfield University",
            ]
        )
    ),
}


@dataclass
class PageRecord:
    url: str
    title: str
    text: str
    category: str  # kept | dynamic | skipped | error
    rel_path: str = ""


# ---------------------------------------------------------------- helpers
def canonical(url: str) -> str | None:
    """Normalise an internal URL; None if external, binary or not crawlable."""
    try:
        u = urlparse(url)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host and not re.search(r"(^|\.)soill2030\.eu$", host):
        return None
    if u.scheme not in ("", "http", "https"):
        return None
    path = re.sub(r"/+$", "", u.path) or "/"
    if BINARY_EXT.search(path):
        return None
    # query strings are listing pages / pagination: ignore
    return urlunparse(("https", "www.soill2030.eu", path, "", "", ""))


def classify(url: str) -> str:
    path = urlparse(url).path or "/"
    if DYNAMIC_PATTERN.search(path):
        return "dynamic"
    if SKIP_PATTERN.search(path):
        return "skipped"
    return "kept"


def section_for(path: str) -> str:
    for prefix, name in SECTIONS:
        if path.startswith(prefix):
            return name
    return DEFAULT_SECTION


def slug_for(path: str) -> str:
    if path in ("", "/"):
        return "home"
    return re.sub(r"[^a-z0-9]+", "-", path.strip("/").split("/")[-1].lower()).strip("-")


def rel_path_for(url: str) -> str:
    path = urlparse(url).path or "/"
    return f"{WEB_ROOT_NAME}/{section_for(path)}/{slug_for(path)}.txt"


def strip_dynamic_sections(text: str) -> str:
    out: list[str] = []
    drop_level = 0
    for line in text.split("\n"):
        m = re.match(r"^(#+) (.*)", line)
        if m:
            level = len(m.group(1))
            if drop_level and level <= drop_level:
                drop_level = 0
            if STRIP_SECTIONS.search(m.group(2)):
                drop_level = level
                continue
        if drop_level:
            continue
        if re.match(r"^Your subscription (could not|has been)", line):
            continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def html_to_text(html: str) -> tuple[str, str]:
    """Return (title, main-content text) using the same rules as the browser snapshot."""
    from bs4 import BeautifulSoup  # local import: only needed for live crawl

    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.get_text(strip=True) if soup.title else "").replace(" | Soill", "")
    main = soup.find("main") or soup.body or soup
    for sel in ["script", "style", "noscript", "form", "nav", "iframe", "button"]:
        for el in main.find_all(sel):
            el.decompose()
    for el in main.select("#system-breadcrumb, .breadcrumb, [aria-label=Breadcrumb], .visually-hidden"):
        el.decompose()

    def clean(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip()

    lines: list[str] = []
    block_tags = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "table"}

    def walk(el) -> None:
        for child in el.find_all(recursive=False):
            tag = child.name
            if re.fullmatch(r"h[1-6]", tag or ""):
                s = clean(child.get_text(" "))
                if s:
                    lines.append("\n" + "#" * int(tag[1]) + " " + s)
            elif tag in ("p", "blockquote"):
                s = clean(child.get_text(" "))
                if s:
                    lines.append(s)
            elif tag == "li":
                s = clean(child.get_text(" "))
                if s:
                    lines.append("- " + s)
            elif tag == "table":
                for tr in child.find_all("tr"):
                    cells = [clean(c.get_text(" ")) for c in tr.find_all(["td", "th"])]
                    if any(cells):
                        lines.append("| " + " | ".join(cells) + " |")
            elif tag == "a" and not child.find(list(block_tags)):
                s = clean(child.get_text(" "))
                if s:
                    lines.append(s)
            elif not child.find_all(recursive=False):
                s = clean(child.get_text(" "))
                if s:
                    lines.append(s)
            else:
                walk(child)

    walk(main)
    deduped: list[str] = []
    for line in lines:
        if not deduped or deduped[-1] != line:
            deduped.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(deduped)).strip()
    return title, text


def page_file_text(title: str, url: str, section: str, body: str) -> str:
    header = (
        f"Title: {title}\n"
        f"Source: SOILL website (www.soill2030.eu)\n"
        f"URL: {url}\n"
        f"Section: {section}\n"
    )
    return header + "\n" + body.strip() + "\n"


# ---------------------------------------------------------------- crawl
def crawl(max_pages: int = 400, timeout: int = 30) -> list[PageRecord]:
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    start = SITE + "/"
    queue: deque[str] = deque([start])
    seen: set[str] = set()
    records: list[PageRecord] = []
    while queue and len(seen) < max_pages:
        url = queue.popleft()
        if url in seen:
            continue
        seen.add(url)
        try:
            resp = session.get(url, timeout=timeout)
        except requests.RequestException as exc:
            records.append(PageRecord(url, "", "", "error"))
            print(f"  error {url}: {exc}", file=sys.stderr)
            continue
        if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
            records.append(PageRecord(url, "", "", "error"))
            continue
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            nxt = canonical(urljoin(url, a["href"]))
            if nxt and nxt not in seen and nxt not in queue:
                queue.append(nxt)
        cat = classify(url)
        title, text = html_to_text(resp.text) if cat == "kept" else (
            (soup.title.get_text(strip=True) if soup.title else "").replace(" | Soill", ""), "")
        records.append(PageRecord(url, title, text, cat))
    return records


def records_from_json(path: Path) -> list[PageRecord]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for r in data:
        url = canonical(r["u"]) or r["u"]
        out.append(PageRecord(url, r.get("t", ""), r.get("x", ""), classify(url)))
    return out


# ---------------------------------------------------------------- write
def write_pages(records: list[PageRecord], *, dry_run: bool) -> dict:
    root = cfg.SOURCE_DOCUMENTS
    summary = {"written": [], "unchanged": [], "empty": [], "dynamic": [], "skipped": []}
    for rec in records:
        path = urlparse(rec.url).path or "/"
        if rec.category == "dynamic":
            summary["dynamic"].append(rec.url)
            continue
        if rec.category != "kept":
            summary["skipped"].append(rec.url)
            continue
        body = MANUAL_TEXT.get(path) or strip_dynamic_sections(rec.text)
        if len(body) < 80:
            summary["empty"].append(rec.url)
            continue
        rec.rel_path = rel_path_for(rec.url)
        title = rec.title.replace(" | Soill", "").strip() or slug_for(path)
        if path == "/":
            title = "SOILL website home page"
        content = page_file_text(title, rec.url, section_for(path), body)
        target = root / rec.rel_path
        if target.is_file() and target.read_text(encoding="utf-8") == content:
            summary["unchanged"].append(rec.rel_path)
            continue
        summary["written"].append(rec.rel_path)
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
    # pages on disk that no longer exist on the site
    kept_paths = {r.rel_path for r in records if r.rel_path}
    web_dir = root / WEB_ROOT_NAME
    summary["no_longer_on_site"] = sorted(
        str(p.relative_to(root)) for p in web_dir.rglob("*.txt")
        if str(p.relative_to(root)) not in kept_paths
    ) if web_dir.is_dir() else []
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    ap.add_argument("--from-json", type=Path, help="build from a saved snapshot instead of crawling")
    ap.add_argument("--max-pages", type=int, default=400)
    args = ap.parse_args()

    if args.from_json:
        records = records_from_json(args.from_json)
    else:
        print(f"Crawling {SITE} …", file=sys.stderr)
        records = crawl(max_pages=args.max_pages)
    summary = write_pages(records, dry_run=args.dry_run)
    summary["run_utc"] = datetime.now(timezone.utc).isoformat()
    summary["mode"] = "json" if args.from_json else "crawl"

    for key in ("written", "unchanged", "empty", "dynamic", "skipped", "no_longer_on_site"):
        print(f"{key:>18}: {len(summary[key])}", file=sys.stderr)
    for p in summary["written"]:
        print(f"  updated: {p}", file=sys.stderr)
    for p in summary["no_longer_on_site"]:
        print(f"  NOT ON SITE ANY MORE (review/retire): {p}", file=sys.stderr)
    if not args.dry_run:
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Report: {REPORT_PATH}", file=sys.stderr)
        print("Next: uv run soill-kb-register  then  uv run soill-process", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
