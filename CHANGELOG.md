# Changelog

All notable changes to `lit-review-v2` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.2.0] - 2026-12-21

### Added
- **Zero-dependency scholarly citation verifier (`scripts/verify_citations.py`)**: Cascades across Crossref DOI lookup, arXiv Atom API, and OpenAlex batch/title search (with polite-pool `--mailto` headers and 429/5xx exponential backoff) to flag retracted/withdrawn papers, chimeric title mismatches, year drift, and non-existent citations in `citation_verification_report.json`.
- **BibTeX & CSL-JSON round-trip support (`scripts/sync_derived.py`)**: Automatically exports `references.bib` and `references.csl.json` from `reference_map.csv` / `cite_key` (opt-out via `--no-bib-export`) and supports deduplicated seed ingestion from existing `.bib` files via `--import-bib <file.bib>`.
- **12 adversarial lint regression tests + offline API mock tests (`tests/test_scripts.py`)**: Seals all 12 red-team bypass vectors (`V01`–`V12`) and validates `verify_citations.py`, BibTeX export/import, and default `review_type` behavior without external network calls in CI.

### Changed
- **Hardened `scripts/review_lint.py` against second-order bypasses**:
  - Cross-checks `screening.full_text_status` against `evidence_table.evidence_strength == "strong"` and detects Chinese abstract/metadata locators as well as vague `strong` locators lacking concrete full-text anchors.
  - Flags empty `claim_registry.csv` on populated multi-study reviews and empty `comparison_matrix.csv` + `conflict_matrix.csv` on `>=3`-study reviews.
  - Upgrades anti-boilerplate checks to catch pairwise column cloning (`>=0.90` similarity or prefix-stripped equality), majority-column repetition (`>=75%`), near-collinear strength–quality mappings (`>=83%`), and stub tokens (`-`, `N/A`, `TBD`, `See paper`).
  - Tightens split catch-all citation detection to require every kept study in `>=5`-paper reviews to appear in at least one narrow citation (`<=3` refs).
  - Enforces protocol criteria (`inclusion_criteria`, `exclusion_criteria`) and reproducible `search_log.csv` (`query_or_seed`, `hit_count`, `search_mode='systematic'`) in `systematic` mode.
  - Checks `claim_registry.csv` `partial_dependency` and `confidence` consistency against supporting study strengths, and validates `draft_section` references against actual Markdown headings.
  - Blocks retained `duplicate`/`preprint_of_published` rows, duplicate `study_id`/DOI double-counting in the kept set, cross-table `screening`↔`evidence_table` bibliographic drift, out-of-window publication years, Chinese & `evidence_table` placeholder authors, and empty/non-numeric `verified` bibliometrics.
- **Cold-start workflow & CLI refinements**:
  - Aligned `scripts/init_review_project.py` default `targeted` `review_type` to `"targeted evidence review"`.
  - Updated `SKILL.md` compatibility to `Python >= 3.8`, clarified STEM/AI primary focus and lightweight inline `<5`-paper boundary, added explicit warning against backticked `[N]` citations in `review_draft.md`, and documented canonical handling of non-DOI ML conference proceedings (PMLR, OpenReview, CVF).

## [2.1.0] - 2026-12-06

### Added
- **Deterministic derived-artifact sync (`scripts/sync_derived.py`)**: Deterministically generates `reference_map.csv`, `claim_confidence.csv`, and `coverage_audit.csv`, updates `metadata.json` counts and `final_year_complete`, supports `--assign-missing-refs` (syncing `bibliometrics.csv` as well), and idempotently renders the numbered `## 参考文献` / `## References` list in `review_draft.md`.
- **Controlled vocabularies (`scripts/schema.py` & `references/schemas.md`)**: Shared `ENUM_SCHEMAS` across 10 project CSVs plus explicit separation between source tables and auto-derived artifacts.
- **Gold calibration example (`references/mini-example.md`)**: Domain-neutral 2-kept + 1-excluded synthetic example demonstrating decoupled `evidence_strength` vs `methodological_quality`, paywalled `verified`/`not_verified` separation, distinct column roles, and concrete claim locators.
- **Agent CLI reference (`references/scripts-cli.md`)**: Concise runtime CLI flags, CWD-independent invocation patterns, and exit codes separated from human installation instructions.
- **Package specification self-tests (`tests/test_skill_spec.py`)**: 7 zero-dependency unit tests guarding open-standard frontmatter, progressive-disclosure length, link integrity, `agents/openai.yaml` alignment, `schema.py` ↔ `schemas.md` column & enum sync, and `CHANGELOG.md` version tracking.
- **Cross-OS & multi-agent installation guide (`README.md`)**: Quick-reference installation table for Codex, Antigravity, Claude Code, and Cursor on Windows, macOS, and Linux.
- **GitHub Actions CI (`.github/workflows/test.yml`)**: Automated cross-OS (`ubuntu-latest`, `windows-latest`) test workflow running all script and Skill-spec unit tests on Python 3.10 and 3.12.

### Changed
- **Open-standard `SKILL.md` alignment**: Added `license`, `compatibility`, `metadata.version`, and `metadata.author`; upgraded `description` to third-person voice with bilingual EN/ZH trigger anchors and explicit routing-level negative boundaries; made `## Invocation` cross-platform neutral with relative script links; removed hardcoded `2026` year text.
- **Semantic & anti-boilerplate `scripts/review_lint.py`**:
  - Added full validation coverage for `conflict_matrix.csv`, `evidence_matrix_by_route.csv`, `claim_confidence.csv`, and `coverage_audit.csv` (13/13 project files checked).
  - Fixed `metadata.json` zero-count bypass bug and `refs_in()` false positives on bracketed years (`[2024]`, `[2024–2026]`), inline/fenced code, variable subscripts (`x[0]`), and Markdown links (`[1](url)`), plus reversed range detection (`[5]–[2]`).
  - Added red-line checks blocking `strong` records with abstract-only locators, placeholder kept authors, malformed DOIs, conference `journal_impact_factor` entries, missing `ref_no`, and un-negated PRISMA/systematic claims in `targeted` mode (with abbreviation-safe sentence splitting).
  - Added anti-boilerplate warnings for constant-column collapse, `method == key_findings == citable_claim` cloning, 100% strength–quality collinearity, missing `search_log.csv` provenance, omitted technical routes, generic claim locators, catch-all citation range masking, and missing rendered references.
- **Upgraded `scripts/init_review_project.py`**: Added `--search-mode targeted|systematic`, `--lang auto|zh|en` for pure-language draft skeletons, and `utf-8-sig` (UTF-8 BOM) CSV headers for clean Windows Excel opening.
- **Expanded `tests/test_scripts.py`**: Grew from 6 to 24 automated tests covering `init_review_project.py`, `sync_derived.py`, and all `review_lint.py` rules (31 total tests including `test_skill_spec.py`).

### Removed
- Removed `references/installation.md` (human installation guidance merged into `README.md`; agent runtime CLI docs moved to `references/scripts-cli.md`).

## [2.0.0] - 2026-10-09

### Added
- Initial release of `lit-review-v2` with `SKILL.md`, `agents/openai.yaml`, `scripts/schema.py`, `scripts/init_review_project.py`, `scripts/review_lint.py`, `references/workflow.md`, `references/schemas.md`, `README.md`, and 6 core unit tests.
