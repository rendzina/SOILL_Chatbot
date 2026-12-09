#!/usr/bin/env python3
"""
Maintain the SOILL knowledge-base register: one row per knowledge item with a
permanent KB ID, version, SHA-256 and change dates.

Single source of truth: data/kb_register.csv
Generated from it:     data/source_catalog.json  (titles + public URLs for citations)
                       data/SOILL_knowledge_base_sources.xlsx (readable view)
Audit trail:           data/kb_changelog.csv (append-only)

What it does on each run:
  * scans SourceDocuments/ for .pdf / .docx / .txt files and hashes them;
  * new file          -> new KB ID (SOILL-KB-0001, …), version 1, logged "added";
  * changed file      -> version + 1, last_changed = today, logged "changed";
  * file gone         -> status "missing_file", logged "missing";
  * time-sensitive website pages (soill/time_sensitive.py) -> status "redirect".
KB IDs are never reused. To retire an item, set its status to "retired" in the
CSV (and move the file out of SourceDocuments/).

Usage:
  uv run soill-kb-register            # update register + catalogue + xlsx
  uv run soill-kb-register --check    # report changes only; exit 1 if any
Afterwards: uv run soill-process  (ingest)  and  uv run soill-source-catalog (sync URLs)

**Created:** 09-12-2026 (UK style).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from soill import config as cfg
from soill import time_sensitive

REGISTER = cfg.DATA_DIR / "kb_register.csv"
CHANGELOG = cfg.DATA_DIR / "kb_changelog.csv"
XLSX = cfg.DATA_DIR / "SOILL_knowledge_base_sources.xlsx"
ID_PREFIX = "SOILL-KB-"

FIELDS = [
    "kb_id", "title", "category", "source_kind", "status", "ingested",
    "source_path", "public_url", "origin", "version", "sha256",
    "date_added", "last_changed", "last_checked", "notes",
]
STATUSES = ("active", "review", "redirect", "missing_file", "retired")

WEB_ROOT = "SOILL website/"


# ------------------------------------------------------------------ io
def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_register() -> list[dict]:
    if not REGISTER.is_file():
        return []
    with REGISTER.open(encoding="utf-8", newline="") as f:
        return [{k: (row.get(k) or "") for k in FIELDS} for row in csv.DictReader(f)]


def save_register(rows: list[dict]) -> None:
    rows.sort(key=lambda r: r["kb_id"])
    with REGISTER.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def append_changelog(events: list[dict]) -> None:
    if not events:
        return
    new = not CHANGELOG.is_file()
    with CHANGELOG.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date_utc", "kb_id", "event", "source", "detail"])
        if new:
            w.writeheader()
        w.writerows(events)


def next_id(rows: list[dict]) -> str:
    nums = [int(m.group(1)) for r in rows if (m := re.match(rf"{ID_PREFIX}(\d+)$", r["kb_id"]))]
    return f"{ID_PREFIX}{(max(nums) + 1) if nums else 1:04d}"


def txt_header(p: Path) -> dict:
    """Read 'Title:' / 'URL:' / 'Section:' header lines written by soill-scrape-web."""
    out = {}
    try:
        for line in p.read_text(encoding="utf-8").splitlines()[:6]:
            m = re.match(r"^(Title|URL|Section):\s*(.+)$", line)
            if m:
                out[m.group(1).lower()] = m.group(2).strip()
    except (OSError, UnicodeDecodeError):
        pass
    return out


def guess_origin(url: str) -> str:
    if not url:
        return "Internal"
    if "zenodo" in url:
        return "Zenodo"
    if "soill2030.app" in url:
        return "SOILL Hub"
    if "soill2030.eu" in url:
        return "SOILL website"
    return "Web"


# ------------------------------------------------------------------ seed
def seed_from_legacy() -> list[dict]:
    """First run only: carry over titles/URLs/notes from the old xlsx + catalogue."""
    rows: list[dict] = []
    catalog = {}
    if cfg.SOURCE_CATALOG_PATH.is_file():
        catalog = json.loads(cfg.SOURCE_CATALOG_PATH.read_text(encoding="utf-8")).get("sources", {})
    legacy = []
    if XLSX.is_file():
        try:
            import openpyxl

            ws = openpyxl.load_workbook(XLSX, read_only=True).worksheets[0]
            for r in ws.iter_rows(min_row=2, values_only=True):
                if r and r[3]:
                    legacy.append(r)
        except Exception as exc:  # noqa: BLE001
            print(f"Could not read legacy xlsx ({exc}); seeding from catalogue only.", file=sys.stderr)
    today = date.today().isoformat()
    for i, r in enumerate(legacy, start=1):
        _, title, category, path, url, _typ, notes = (list(r) + [None] * 7)[:7]
        rows.append({
            "kb_id": f"{ID_PREFIX}{i:04d}", "title": title or "", "category": category or "",
            "source_kind": "document", "status": "active", "ingested": "",
            "source_path": path, "public_url": url or "", "origin": guess_origin(url or ""),
            "version": "1", "sha256": "", "date_added": today, "last_changed": "",
            "last_checked": "", "notes": (notes or "").strip(),
        })
    known = {r["source_path"] for r in rows}
    for path, meta in sorted(catalog.items()):
        if path not in known:
            rows.append({
                "kb_id": next_id(rows), "title": meta.get("title") or Path(path).stem,
                "category": "", "source_kind": "document", "status": "active", "ingested": "",
                "source_path": path, "public_url": meta.get("public_url") or "",
                "origin": guess_origin(meta.get("public_url") or ""), "version": "1",
                "sha256": "", "date_added": today, "last_changed": "", "last_checked": "",
                "notes": "",
            })
    return rows


# ------------------------------------------------------------------ main logic
def update(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    stamp = now.isoformat(timespec="seconds")
    events: list[dict] = []
    root = cfg.SOURCE_DOCUMENTS

    def log(kb, ev, src, detail=""):
        events.append({"date_utc": stamp, "kb_id": kb, "event": ev, "source": src, "detail": detail})

    on_disk = {
        str(p.relative_to(root)): p
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.suffix.lower() in cfg.SUPPORTED_SOURCE_EXTENSIONS
    }
    by_path = {r["source_path"]: r for r in rows if r["source_kind"] != "web_redirect"}

    # existing + new files
    for rel, p in on_disk.items():
        digest = sha256(p)
        row = by_path.get(rel)
        hdr = txt_header(p) if p.suffix.lower() == ".txt" else {}
        if row is None:
            is_web = rel.startswith(WEB_ROOT)
            row = {
                "kb_id": next_id(rows),
                "title": hdr.get("title") or p.stem,
                "category": f"Website – {hdr.get('section', '')}".rstrip(" –") if is_web else "",
                "source_kind": "web_page" if is_web else "document",
                "status": "active", "ingested": "yes", "source_path": rel,
                "public_url": hdr.get("url", ""), "origin": guess_origin(hdr.get("url", "")),
                "version": "1", "sha256": digest, "date_added": today,
                "last_changed": today, "last_checked": today,
                "notes": "Scraped from public website; refresh with soill-scrape-web" if is_web else "",
            }
            rows.append(row)
            by_path[rel] = row
            log(row["kb_id"], "added", rel)
            continue
        row["ingested"] = "yes"
        row["last_checked"] = today
        if row["status"] == "missing_file":
            row["status"] = "active"
            log(row["kb_id"], "restored", rel)
        if hdr.get("url") and not row["public_url"]:
            row["public_url"] = hdr["url"]
        if not row["sha256"]:
            row["sha256"] = digest
            row["last_changed"] = row["last_changed"] or today
            log(row["kb_id"], "baseline", rel, "first hash recorded")
        elif row["sha256"] != digest:
            row["version"] = str(int(row["version"] or "1") + 1)
            row["sha256"] = digest
            row["last_changed"] = today
            log(row["kb_id"], "changed", rel, f"now v{row['version']}")

    # files that disappeared
    for row in rows:
        if row["source_kind"] in ("document", "web_page") and row["source_path"] not in on_disk:
            row["ingested"] = "no"
            if row["status"] not in ("missing_file", "retired"):
                row["status"] = "missing_file"
                log(row["kb_id"], "missing", row["source_path"], "file not in SourceDocuments")

    # time-sensitive redirect pages
    by_url = {r["public_url"]: r for r in rows if r["source_kind"] == "web_redirect"}
    for rd in time_sensitive.REDIRECTS:
        row = by_url.get(rd.url)
        if row is None:
            row = {
                "kb_id": next_id(rows), "title": rd.title, "category": "Website – time-sensitive",
                "source_kind": "web_redirect", "status": "redirect", "ingested": "no",
                "source_path": "", "public_url": rd.url, "origin": "SOILL website",
                "version": "", "sha256": "", "date_added": today, "last_changed": "",
                "last_checked": today,
                "notes": "Not ingested: changes often. Chatbot sends users to this page "
                         f"for {rd.label}.",
            }
            rows.append(row)
            log(row["kb_id"], "added", rd.url, "redirect")
        row["last_checked"] = today
    return rows, events


def write_catalog(rows: list[dict]) -> None:
    sources = {}
    for r in rows:
        if r["source_kind"] == "web_redirect" or r["ingested"] != "yes":
            continue
        url = r["public_url"].strip()
        sources[r["source_path"]] = {
            "kb_id": r["kb_id"],
            "title": r["title"] or None,
            "is_public": bool(url),
            "public_url": url or None,
        }
    payload = {
        "version": 2,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "notes": "GENERATED from data/kb_register.csv by `uv run soill-kb-register`. "
                 "Edit the register, not this file. Then run `uv run soill-source-catalog`.",
        "sources": dict(sorted(sources.items())),
    }
    cfg.SOURCE_CATALOG_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_xlsx(rows: list[dict]) -> None:
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("openpyxl not installed: skipped xlsx view.", file=sys.stderr)
        return
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "KB register"
    cols = ["kb_id", "title", "category", "source_kind", "status", "ingested", "version",
            "last_changed", "public_url", "source_path", "origin", "date_added",
            "last_checked", "notes", "sha256"]
    ws.append(cols)
    fills = {"active": "E2EFDA", "redirect": "DDEBF7", "review": "FFF2CC",
             "missing_file": "F8CBAD", "retired": "D9D9D9"}
    for r in sorted(rows, key=lambda x: x["kb_id"]):
        ws.append([r[c] for c in cols])
        fill = fills.get(r["status"])
        if fill:
            ws.cell(ws.max_row, cols.index("status") + 1).fill = PatternFill("solid", fgColor=fill)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="375623")
    widths = {"kb_id": 15, "title": 55, "category": 28, "source_kind": 13, "status": 13,
              "ingested": 9, "version": 8, "last_changed": 12, "public_url": 50,
              "source_path": 60, "origin": 14, "date_added": 12, "last_checked": 12,
              "notes": 60, "sha256": 20}
    for i, c in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(c, 15)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    if CHANGELOG.is_file():
        ws2 = wb.create_sheet("Change log")
        with CHANGELOG.open(encoding="utf-8", newline="") as f:
            for row in csv.reader(f):
                ws2.append(row)
        for c in ws2[1]:
            c.font = Font(bold=True)
        for col, w in zip("ABCDE", (22, 15, 11, 70, 40)):
            ws2.column_dimensions[col].width = w

    ws3 = wb.create_sheet("How to use")
    guide = [
        "This workbook is GENERATED. Edit data/kb_register.csv, then run: uv run soill-kb-register",
        "",
        "Status values:",
        "active: file is in SourceDocuments and ingested",
        "review: ingested but needs a decision (e.g. may be out of date)",
        "redirect: time-sensitive web page; not ingested, the chatbot links to it",
        "missing_file: listed in the register but the file is not in SourceDocuments",
        "retired: deliberately removed; KB ID is never reused",
        "",
        "Workflow:",
        "1. Add/replace files in SourceDocuments (website pages: uv run soill-scrape-web)",
        "2. uv run soill-kb-register   (assigns KB IDs, bumps versions, logs changes)",
        "3. uv run soill-process       (re-embeds only new/changed files)",
        "4. uv run soill-source-catalog  (pushes titles/URLs used in citations)",
    ]
    for line in guide:
        ws3.append([line])
    ws3.column_dimensions["A"].width = 100
    for cell in ws3["A"]:
        cell.alignment = Alignment(wrap_text=True)
    wb.save(XLSX)


def main() -> int:
    ap = argparse.ArgumentParser(description="Update the SOILL KB register.")
    ap.add_argument("--check", action="store_true", help="report only; exit 1 if anything changed")
    args = ap.parse_args()

    rows = load_register()
    seeded = False
    if not rows:
        rows = seed_from_legacy()
        seeded = True
        print(f"Seeded register with {len(rows)} legacy row(s).", file=sys.stderr)
    rows, events = update(rows)

    counts: dict[str, int] = {}
    for e in events:
        counts[e["event"]] = counts.get(e["event"], 0) + 1
    for e in events:
        if e["event"] != "baseline":
            print(f"  {e['event']:>8}  {e['kb_id']}  {e['source']}  {e['detail']}", file=sys.stderr)
    print("Summary: " + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "no changes"),
          file=sys.stderr)
    status_counts: dict[str, int] = {}
    for r in rows:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    print("Register: " + ", ".join(f"{k}={v}" for k, v in sorted(status_counts.items())), file=sys.stderr)

    if args.check:
        real = [e for e in events if e["event"] not in ("baseline",)]
        return 1 if (real or seeded) else 0

    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    save_register(rows)
    append_changelog(events)
    write_catalog(rows)
    write_xlsx(rows)
    print(f"Wrote {REGISTER.name}, {CHANGELOG.name}, {cfg.SOURCE_CATALOG_PATH.name}, {XLSX.name}",
          file=sys.stderr)
    if any(e["event"] in ("added", "changed", "missing") for e in events):
        print("Next: uv run soill-process  then  uv run soill-source-catalog", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
