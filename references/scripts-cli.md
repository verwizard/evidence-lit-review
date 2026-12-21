# Script CLI Reference (v3.0)

All 6 helper scripts use **100% Python standard library** (`Python >= 3.8`, zero third-party packages) and run from any working directory via `<skill_dir>/scripts/<script_name>.py`. Skip these scripts for short inline `<5`-paper questions that do not need a persisted project folder.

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

# Mode C: Live bibliometrics enrichment (OpenAlex / Crossref citation counts + built-in CCF conference tiers)
python "<skill_dir>/scripts/lit_search.py" "<project_dir>" \
  --enrich-bibliometrics [--mailto "<you@example.edu>"]
```

- Deduplicates across existing `screening.csv` and across APIs by normalized DOI, base `arxiv_id`, `openreview_id`, and `>=0.92` normalized title similarity.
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
