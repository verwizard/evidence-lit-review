# Script CLI Reference (v3.2)

All 10 helper scripts use **100% Python standard library** (`Python >= 3.8`, zero mandatory third-party packages; `fetch_open_fulltext.py` optionally detects local `pymupdf`/`pypdf`/`pdfplumber` for PDF parsing) and run from any working directory via `<skill_dir>/scripts/<script_name>.py`. Skip these scripts for short inline `<5`-paper questions that do not need a persisted project folder.

## 1. Initialize a blank v3 project (`init_review_project.py`)

```bash
python "<skill_dir>/scripts/init_review_project.py" \
  --output "<project_dir>" \
  --topic "<topic>" \
  --start-year <YYYY> \
  --end-year <YYYY> \
  [--cutoff-date <YYYY-MM-DD>] \
  [--search-mode targeted|systematic] \
  [--lang auto|zh|en] \
  [--ai-model "<model_or_agent_id>"] \
  [--review-type "<custom review label>"]
```

- Refuses to overwrite a non-empty `--output` directory (exit code non-zero).
- Writes `metadata.json` (`schema_version: "3.0"`, `final_year_complete`, and `ai_assistance_disclosure`), UTF-8-BOM (`utf-8-sig`) headers for the 10 `v3.0` CSV tables, and a language-matched `review_draft.md` skeleton including the Section `2.1` AI disclosure subsection.

## 2. Multi-source search, citation snowballing & bibliometrics enrichment (`lit_search.py`)

```bash
# Mode A: Multi-source keyword search (OpenAlex + arXiv + Crossref + optional Semantic Scholar)
python "<skill_dir>/scripts/lit_search.py" "<project_dir>" \
  --query "<keywords>" \
  [--sources openalex,arxiv,crossref,s2] \
  [--start-year <YYYY>] [--end-year <YYYY>] \
  [--max-results 20] [--sort relevance|citations] \
  [--mailto "<you@example.edu>"]

# Mode B: Backward & forward citation graph snowballing from seed DOIs, arXiv IDs, W-IDs, or Rxx IDs
python "<skill_dir>/scripts/lit_search.py" "<project_dir>" \
  --snowball-from "10.1126/science.adh2586,R01" \
  [--direction both|backward|forward] \
  [--max-results 20] [--mailto "<you@example.edu>"]

# Mode C: Batch-upgrade published arXiv preprints in screening.csv to peer-reviewed versions
python "<skill_dir>/scripts/lit_search.py" "<project_dir>" \
  --upgrade-preprints [--only-kept] [--records R01,R15] [--dry-run] [--mailto "<you@example.edu>"]

# Mode D: Live bibliometrics enrichment (OpenAlex / Crossref citation counts + built-in CCF conference tiers)
python "<skill_dir>/scripts/lit_search.py" "<project_dir>" \
  --enrich-bibliometrics [--mailto "<you@example.edu>"]
```

- Deduplicates across existing `screening.csv` and across APIs by normalized DOI, base `arxiv_id`, `openreview_id`, and `>=0.92` normalized title similarity.
- `--upgrade-preprints`: checks preprint rows in `screening.csv` against OpenAlex (falling back to Crossref on `429`), upgrades matching peer-reviewed venue/year/DOI/URL in place while preserving `record_id`, `arxiv_id`, `final_decision`, and `full_text_status` (runs before `--enrich-bibliometrics` when combined). Use `--only-kept` or `--records` during incremental updates; upgrades whose publication year exceeds `metadata.json` `[start_year, end_year]` are flagged with `"outside_window": true`.
- Auto-excludes retracted/withdrawn records in Pass B (`final_decision = exclude`) so retracted papers never silently enter `evidence_table.csv`.
- Detects optional `OPENALEX_API_KEY` and `S2_API_KEY` environment variables automatically; if keyless OpenAlex hits a shared-IP `HTTP 429` budget limit, `--query`, `--snowball-from` (backward DOI reference graph), and `--enrich-bibliometrics` automatically fall back to Crossref REST API.

## 3. Synchronize derived tables, BibTeX/CSL-JSON, and bibliography (`sync_derived.py`)

```bash
python "<skill_dir>/scripts/sync_derived.py" "<project_dir>" \
  [--import-bib "<seeds.bib>"] \
  [--assign-missing-refs] \
  [--no-bib-export] \
  [--no-draft-refs]
```

- `--import-bib <seeds.bib>`: deduplicates BibTeX entries (extracting `doi`, `eprint`/`arxiv_id`, and `openreview_id`), appends candidates to `screening.csv`, and logs `search_method = "seed_import"` in `search_log.csv`.
- `--assign-missing-refs`: assigns sequential `[N]` numbers to `evidence_table.csv` rows missing `ref_no` while preserving existing numbers during incremental updates.
- Joins `screening.csv` + `evidence_table.csv` into `reference_map.csv`, syncs baseline rows and CCF conference tiers in `bibliometrics.csv`, recomputes `coverage_audit.csv` and `metadata.json` counts, exports `references.bib` + `references.csl.json`, and updates `## 参考文献` / `## References` in `review_draft.md`.

## 4. Verify bibliographic records against scholarly APIs (`verify_citations.py`)

```bash
python "<skill_dir>/scripts/verify_citations.py" "<project_dir>" \
  [--mailto "<you@example.edu>"] \
  [--include-excluded] \
  [--similarity-threshold 0.85] \
  [--fail-on-unverified] \
  [--output "<report_json_path>"]
```

- Cascades across arXiv Atom API (using `arxiv_id`), Crossref DOI lookup, OpenAlex batch/title lookup, and OpenReview Notes API v2 fallback (using `openreview_id`).
- Writes `citation_verification_report.json` and exits `0` when zero `retracted`, `title_mismatch_chimera`, or `not_found` records are detected (`1` otherwise; add `--fail-on-unverified` to also fail on `network_error` or `year_mismatch`).

## 5. Validate structural, semantic, and AI-disclosure rules (`review_lint.py`)

```bash
python "<skill_dir>/scripts/review_lint.py" "<project_dir>" \
  [--strict] \
  [--output "<report_json_path>"]
```

- Checks all 10 `v3.0` CSV tables, primary/foreign keys, controlled vocabularies, `arxiv_id`/`openreview_id`/DOI syntax, duplicate `study_id`/DOI/`arxiv_id`/`openreview_id` double-counting, `strong` full-text locator gates, anti-boilerplate rules, `screening`↔`reference_map` sync, narrow prose citation coverage, and Cochrane-RAISE / PRISMA-trAIce AI disclosure.
- `--strict`: upgrades missing or incomplete `ai_assistance_disclosure` (`model_or_agent`, `human_verification_status`, or draft disclosure prose) from `warning` to `error` (`exit code 1`).

## 6. Migrate legacy `v2.x` projects to `v3.0` (`migrate_v2_to_v3.py`)

```bash
python "<skill_dir>/scripts/migrate_v2_to_v3.py" "<v2_project_dir>" \
  (--output "<v3_project_dir>" | --in-place) \
  [--ai-model "<model_label>"]
```

- Backfills bibliographic fields from `v2` `evidence_table.csv` into `screening.csv`, extracts `arxiv_id`/`openreview_id`, trims `evidence_table.csv` to 21 columns, upgrades `search_log.csv`/`comparison_matrix.csv`/`bibliometrics.csv`, deletes obsolete `claim_confidence.csv`, normalizes legacy enums (`higher` → `high`), adds `schema_version: "3.0"` + `ai_assistance_disclosure`, and runs `sync_derived.py`.

## 7. Fetch dual-tier open full text & extract structured tables (`fetch_open_fulltext.py`)

```bash
python "<skill_dir>/scripts/fetch_open_fulltext.py" "<project_dir>" \
  [--records R01,R02] \
  [--all-candidates] \
  [--local-pdf-dir "<pdf_folder>"] \
  [--output-dir "<cache_dir>"] \
  [--max-chars-per-section 4000] \
  [--high-value-chars 12000] \
  [--low-value-chars 1800] \
  [--uniform-budget] \
  [--tables-only] \
  [--section-filter "experiment|result|ablation|limitation"] \
  [--show-section "4.3|Ablation"] \
  [--update-screening-status] \
  [--force]
```

- Resolves kept papers (or `--records` / `--all-candidates`) through a stdlib-first cascade: local PDF (`--local-pdf-dir`) → official `arxiv.org/html/<id>` (100% stdlib `HTMLParser` extracting section outlines, lossless figure-scoped Markdown tables, figure captions, and section prose) → open PDFs (ACL Anthology, OpenReview, arXiv PDF via optional installed `fitz`/`pypdf`/`PyPDF2`/`pdfplumber`) → arXiv API abstract/comment fallback → Crossref/OpenAlex official abstract fallback for non-arXiv paywalled DOIs (`source_mode: "doi_abstract"`).
- Writes dual-tier caches for every full-text source: `<project_dir>/_fulltext_cache/<record_id>.full.md` (100% lossless archive) and `<record_id>.md` (role-adaptive working card: `12,000` chars for method/experiment/ablation/limitation sections, `1,800` chars for intro/related work, `4,000` chars for standard sections, with inline `--show-section` drill-down hints whenever a section exceeds budget), plus `manifest.json`.
- `--show-section "<regex>"`: prints matching section(s) or table(s) losslessly from `<record_id>.full.md` directly to stdout (fetching on demand if absent).

## 8. Schema-validated JSON/JSONL incremental upsert (`upsert_records.py`)

```bash
python "<skill_dir>/scripts/upsert_records.py" "<project_dir>" \
  --table evidence_table.csv \
  (--input "<rows.json|rows.jsonl>" | --stdin) \
  [--mode upsert|append|replace] \
  [--strict-enums] \
  [--ignore-unknown-columns] \
  [--dry-run]
```

- Upserts JSON objects, arrays, `{"rows": [...]}` wrappers, or JSONL lines into any of the 10 `v3.0` CSV tables by canonical primary key, preserving untouched columns during partial-patch updates.
- Rejects typos in column names by default, validates controlled-vocabulary enums (`--strict-enums` fails on invalid values), and writes canonical UTF-8-BOM (`utf-8-sig`) CSV cleanly on Windows/macOS/Linux.

## 9. Map-Reduce batch planner, merger & cross-batch drift auditor (`plan_extract_batches.py`)

```bash
# Map: stratify >=10 kept papers into balanced 3-5 paper briefs + backend-agnostic batch_plan.json
python "<skill_dir>/scripts/plan_extract_batches.py" "<project_dir>" \
  --plan [--batch-size 4] [--routes "route-1,route-2"] [--unextracted-only]

# Reduce: upsert _batches/batch_*_evidence.json into evidence_table.csv + run 5 cross-batch drift checks
python "<skill_dir>/scripts/plan_extract_batches.py" "<project_dir>" \
  --merge [--strict-enums] [--dry-run]

# Audit-only: run the 5 drift checks on an existing project without writing CSV
python "<skill_dir>/scripts/plan_extract_batches.py" "<project_dir>" --audit-only
```

- Stratifies targets by `(document_type, year)` and emits `_batches/batch_plan.json` (backend-agnostic task descriptor compatible with host subagents, single-agent loops, and future external API runners) plus per-batch `_batches/batch_NN_brief.md` files.
- `--merge` / `--audit-only` writes `_batches/batch_drift_report.json` flagging missing extractions, route vocabulary drift or near-duplicates (`SequenceMatcher >= 0.78`), cross-batch `methodological_quality` skew (`100%` vs `0%` `high`), late-batch analytical depth fatigue (`<50%` of project median), and `strong` locators referencing truncated sections in `<record_id>.md`.

## 10. Deterministic numeric grounding verifier (`verify_numeric_grounding.py`)

```bash
python "<skill_dir>/scripts/verify_numeric_grounding.py" "<project_dir>" \
  [--cache-dir "<cache_dir>"] \
  [--records R01,R02] \
  [--output "<report_json_path>"] \
  [--fail-on-ungrounded]
```

- Cross-checks quantitative metrics across `evidence_table.csv` (`outcomes`, `key_findings`, `citable_claim`), non-coverage `claim_registry.csv` claims, and empirical `[N]`-cited sentences in `review_draft.md` against `_fulltext_cache/<record_id>.full.md` (falling back to `<record_id>.md`; skipping uncached records).
- Strips non-metric noise (citations, section/table/page locators, calendar years, model/benchmark names, small structural integers) and matches across 4 tiers: `exact`, `scaled_percent` (`92% ↔ 0.92`), `rounded`, and local-block `derived_delta_or_ratio` (same table row/column, paragraph, or sentence).
- Writes `numeric_grounding_report.json` (auto-cross-checked as `warning` by `review_lint.py` Section 14) and exits `0` by default (`1` only when `--fail-on-ungrounded` is specified and ungrounded numbers remain).
