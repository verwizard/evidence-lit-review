# Scholarly MCP Integration & Zero-MCP Fallback Guide

`evidence-lit-review` runs standalone anywhere Python `>= 3.8` is available via its zero-dependency `scripts/lit_search.py` and `scripts/verify_citations.py`. When the host agent environment also exposes academic MCP servers, route discovery and full-text inspection using the priority table below while keeping `screening.csv` and `search_log.csv` as the single auditable ledger.

## 1. Capability Routing Table

| Review stage | Connected MCP server (preferred when available) | Built-in zero-dependency CLI (always available / batch default) | Required ledger update |
| :--- | :--- | :--- | :--- |
| **Seed ingestion from Zotero / Mendeley** | `zotero` MCP (export collection/tag items to `.bib` or read full-text attachments) | `python scripts/sync_derived.py <dir> --import-bib <seeds.bib>` | Logs `search_method = "seed_import"` in `search_log.csv` and deduplicates into `screening.csv` |
| **Multi-source keyword retrieval** | `openalex`, `semantic-scholar`, or `arxiv` MCP for interactive query refinement | `python scripts/lit_search.py <dir> --query "..." --sources openalex,arxiv,s2` | Logs `search_method = "keyword_search"`, hit counts, and `Rxx` IDs in `search_log.csv` |
| **Citation graph snowballing** | `openalex` or `semantic-scholar` MCP reference/citation tools | `python scripts/lit_search.py <dir> --snowball-from "R01,R02" --direction both` | Logs `backward_snowball` / `forward_snowball` rows in `search_log.csv` |
| **Full-text PDF / HTML inspection** | `zotero` attachment reader, `arxiv` HTML/PDF reader, or host file/browser tools | Host `read_file` on local PDFs or open-access URLs surfaced in `citation_verification_report.json` (`oa_url`) | Set `full_text_status = full_text` and concrete `Sec./Table/p.` `evidence_locator` before marking `strong` |
| **Citation & retraction forensics** | `crossref` / `openalex` MCP spot checks | `python scripts/verify_citations.py <dir> --mailto <email>` | Produces `citation_verification_report.json` and records tool execution in `metadata.json` |
| **Bibliometrics enrichment** | `openalex` MCP venue/citation lookup | `python scripts/lit_search.py <dir> --enrich-bibliometrics` | Populates `citation_count`, `citation_as_of`, and built-in CCF conference tiers in `bibliometrics.csv` |

## 2. Zotero / Reference Manager Bridge Pattern

1. If `zotero` MCP is connected and exposes BibTeX export, export the user's target collection to `<project_dir>/zotero_seeds.bib` and run `python scripts/sync_derived.py <project_dir> --import-bib <project_dir>/zotero_seeds.bib` (remove the temporary seed file or keep it clearly named outside the 10 core CSV tables).
2. If `zotero` MCP returns structured JSON items without `.bib` export, write deduplicated rows directly to `screening.csv` (populating `doi`, `arxiv_id`, `openreview_id`, and `candidate_source = "Q01 Zotero MCP collection"`) and add a matching `Q01` row (`search_method = "seed_import"`) in `search_log.csv`.
3. On completion, `sync_derived.py` automatically exports `references.bib` and `references.csl.json` so the curated kept studies can be re-imported straight back into Zotero, JabRef, Overleaf, or Pandoc.

## 3. Non-Bypass Rule for MCP Results

Never paste raw MCP search snippets directly into `review_draft.md` or `evidence_table.csv` without:
1. Assigning `Rxx` / `Sxx` records in `screening.csv` and logging provenance in `search_log.csv`;
2. Running `scripts/verify_citations.py` and `scripts/sync_derived.py`;
3. Passing `scripts/review_lint.py` (with `--strict` when enforcing full Cochrane-RAISE / PRISMA-trAIce disclosure).
