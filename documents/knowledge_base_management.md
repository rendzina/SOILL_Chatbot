# Knowledge base management

*Created 09-12-2026.*

## The register

`data/kb_register.csv` is the single source of truth for the knowledge base. Every item has a permanent **KB ID** (`SOILL-KB-0001`, …) that is never reused.

| Column | Meaning |
|---|---|
| `kb_id` | Permanent identifier |
| `title`, `category` | Human-readable title and theme |
| `source_kind` | `document` (PDF/DOCX/TXT we hold), `web_page` (scraped from soill2030.eu), `web_redirect` (time-sensitive page, not ingested) |
| `status` | `active`, `review` (needs a decision), `redirect`, `missing_file`, `retired` |
| `ingested` | `yes` if the file is in `SourceDocuments/` |
| `source_path` | Path under `SourceDocuments/` (key used by ingest and citations) |
| `public_url` | Link shown to users in citations |
| `version`, `sha256`, `last_changed` | Bumped automatically when the file content changes |
| `date_added`, `last_checked`, `notes` | Housekeeping |

Generated from the register (do not edit by hand):

- `data/source_catalog.json`: titles and public URLs used for citations
- `data/SOILL_knowledge_base_sources.xlsx`: readable view with a change-log sheet
- `data/kb_changelog.csv`: append-only audit trail (added / changed / missing)

## Routine update

```bash
uv run soill-scrape-web          # refresh website pages (run on a laptop with internet)
uv run soill-kb-register         # assign IDs, bump versions, log changes
uv run soill-process             # re-embed only new or changed files
uv run soill-source-catalog      # push titles/URLs to Postgres
```

`uv run soill-kb-register --check` reports changes without writing (exit code 1 if anything changed), useful before a release.

To retire an item: move its file out of `SourceDocuments/`, set `status` to `retired` in the CSV, then run the routine above.

## Website content

`soill-scrape-web` crawls www.soill2030.eu and writes one `.txt` per page under `SourceDocuments/SOILL website/<section>/`. Each file starts with `Title:`, `URL:` and `Section:` lines; there is no date in the file, so its hash only changes when the page itself changes.

Time-sensitive pages are **not** ingested: events, news, funding call topics, matchmaking, publications list, videos and newsletters. They are listed in `packages/soill/src/soill/time_sensitive.py`; the chatbot prompt tells the model to send users to those pages rather than quote dates or deadlines. Edit that file if the website structure changes.

The 9 December 2026 snapshot was taken through a browser (the cloud shell could not reach the site) and is kept in `data/web_snapshots/` so it can be rebuilt with `uv run soill-scrape-web --from-json <file>`.
