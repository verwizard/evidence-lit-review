# Script CLI Reference

All helper scripts use only the Python standard library and run from any working directory when invoked via `<skill_dir>/scripts/<script_name>.py`. Skip these scripts for brief inline questions that do not need a persisted review folder.

## 1. Initialize a blank project (`init_review_project.py`)

```bash
python "<skill_dir>/scripts/init_review_project.py" \
  --output "<project_dir>" \
  --topic "<topic>" \
  --start-year <YYYY> \
  --end-year <YYYY> \
  --cutoff-date <YYYY-MM-DD> \
  [--search-mode targeted|systematic] \
  [--lang auto|zh|en] \
  [--review-type "<custom review label>"]
```

- Refuses to overwrite a non-empty `--output` directory (exit code non-zero).
- `--search-mode`: defaults to `targeted`. Use `systematic` only when the user supplies a reproducible systematic-search protocol and complete export records.
- `--lang`: defaults to `auto` (selects Chinese headings when `--topic` contains CJK characters, otherwise English headings). Pass `zh` or `en` to force draft heading language.
- Writes `metadata.json` (computing `final_year_complete` from `--cutoff-date` and `--end-year`), UTF-8-BOM (`utf-8-sig`) CSV headers for all tables in `scripts/schema.py`, and a language-matched `review_draft.md` skeleton.

## 2. Synchronize derived tables, BibTeX/CSL-JSON, and bibliography (`sync_derived.py`)

```bash
python "<skill_dir>/scripts/sync_derived.py" "<project_dir>" \
  [--import-bib "<seeds.bib>"] \
  [--assign-missing-refs] \
  [--no-bib-export] \
  [--no-draft-refs]
```

Run after filling source tables (`screening.csv`, `evidence_table.csv`, `claim_registry.csv`, `bibliometrics.csv`) and drafting `review_draft.md` (or run earlier with `--import-bib` to ingest seed candidates from a `.bib` file):

- `--import-bib <seeds.bib>`: parses a BibTeX file using only the stdlib, skips entries whose normalized DOI or title already exist in `screening.csv`, appends unique records with sequential `Rxx`/`Sxx` IDs, and logs an import entry in `search_log.csv`.
- `--assign-missing-refs`: assigns sequential `[N]` numbers (continuing past the highest existing `ref_no`) to any `evidence_table.csv` rows with an empty `ref_no`, preserving old numbers during incremental updates, and syncs `ref_no` into `bibliometrics.csv`.
- Deterministically regenerates `reference_map.csv`, `claim_confidence.csv`, and `coverage_audit.csv`.
- Exports `references.bib` (BibTeX) and `references.csl.json` (CSL-JSON) using `cite_key` unless `--no-bib-export` is passed.
- Recomputes `candidate_count`, `keep_count`, `exclude_count`, `strong_count`, `partial_count`, and `final_year_complete` in `metadata.json`.
- Renders or updates the numbered `## 参考文献` / `## References` section in `review_draft.md` (preserving any trailing `## ` sections such as appendices) unless `--no-draft-refs` is passed.

## 3. Verify bibliographic records against scholarly APIs (`verify_citations.py`)

```bash
python "<skill_dir>/scripts/verify_citations.py" "<project_dir>" \
  [--mailto "<you@example.edu>"] \
  [--include-excluded] \
  [--similarity-threshold 0.85] \
  [--fail-on-unverified] \
  [--output "<report_json_path>"]
```

- Uses only Python stdlib HTTPS requests to cascade across Crossref DOI lookup, arXiv Atom API, and OpenAlex batch/title lookup.
- Defaults to verifying `final_decision == "keep"` records (pass `--include-excluded` to check all `screening.csv` candidates) and writes `<project_dir>/citation_verification_report.json`.
- Flags `retracted` (including OpenAlex `is_retracted` and withdrawn arXiv records), `title_mismatch_chimera` (normalized title similarity below threshold), `year_mismatch`, `not_found`, and `network_error`.
- **Exit code `0`**: zero `retracted`, `title_mismatch_chimera`, or `not_found` records (pass `--fail-on-unverified` to also fail on `network_error` or `year_mismatch`).

## 4. Validate structural and semantic rules (`review_lint.py`)

```bash
python "<skill_dir>/scripts/review_lint.py" "<project_dir>" [--output "<report_json_path>"]
```

- Defaults `--output` to `<project_dir>/review_lint_report.json` and prints the JSON report to stdout.
- **Exit code `0` (`status: "pass"`)**: zero `error` issues. Inspect and resolve `warning` items (such as majority-column boilerplate, pairwise column cloning, stub cells, vague `strong` locators, out-of-window years, missing `draft_section` headings, broad `>3`-ref range masking, or missing rendered references) before final delivery.
- **Exit code `1` (`status: "fail"`)**: one or more structural, relational, or boundary `error` issues (missing files/columns, broken foreign keys, duplicate `study_id`/DOI or retained `duplicate`/`preprint_of_published` rows, `screening.full_text_status` vs `strong` contradictions, `strong` rows citing only EN/ZH abstracts, empty `claim_registry.csv` on populated reviews, 100%-partial claims declaring `partial_dependency='none'`, placeholder authors in `screening.csv` or `evidence_table.csv`, malformed DOIs, invalid/empty `verified` bibliometrics, out-of-sync `claim_confidence.csv`, cross-table `screening`↔`evidence_table` drift, un-negated PRISMA/systematic claims in `targeted` mode, or `systematic` mode without protocol criteria and `search_log` hit counts).
- Scope note: `review_lint.py` verifies internal structural, relational, and boundary consistency; run `verify_citations.py` for external bibliographic existence and retraction checks.
