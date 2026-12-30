# Changelog

All notable changes to `evidence-research-skills` (evolved from `evidence-lit-review` / `lit-review-v2`) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [4.2.1] - 2026-12-30

### Fixed
- **Next-generation OpenAI API compatibility, `--reasoning-effort` support & 1-shot extraction hardening (`packages/evidence_core/llm_batch_runner.py`, `plan_extract_batches.py`)**: Added `--reasoning-effort low|medium|high|xhigh` (included in SQLite cache keys with automatic HTTP 400 fallback), automatically omitted `temperature: 0.0` for `o1`/`o3`/`o4`/`gpt-5*`/`gpt-6*` models, case-normalized controlled enum fields before validation, and clarified full-text `evidence_strength` / `evidence_checked` rules in the stable system prefix.
- **Locator regex false positives (`packages/evidence_core/numeric_grounding.py`)**: Support LaTeX non-breaking ties (`Appendix~D.1`, `Sec.~4.2`) in `EN_LOCATOR_RE`, dotted appendix/table references (`附录 D.1`) in `ZH_LOCATOR_RE`, and letter-preceded boundaries in `CAND_NUM_RE` so tokens like `D.1` never emit spurious `.1` grounding errors.
- **Polite arXiv rate-limiting & progress visibility (`packages/evidence_core/scholarly_api.py`, `skills/evidence-exp-architect/scripts/novelty_probe.py`)**: Enforce 3-second per-host spacing on `export.arxiv.org`, trim `AND` query clauses to top 4 distinctive terms, and stream per-claim progress lines to `stderr`.
- **HITL gate review brief safety & UX polish (`skills/*/scripts/gate.py`, `survey_lint.py`)**: Render a prominent `> [!WARNING]` degraded-recall banner in `gate1_candidates.md` whenever `novelty_audit.json` contains API warnings; add plain-language confirmation examples and `>= 15s` cooldown hints across all 3 gate briefs; accurately count `verified_bounded` rows and list `reasoning_graph.json` subsections in `gate_outline_review.md`; remove backticks around rendered math in `gate_architecture_review.md`; and include `docx_verify_xml` summary counts in `survey_lint_report.json`.

## [4.2.0] - 2026-12-27

### Added
- **Layer-3 single-paper isolated (`batch_size=1`) HTTP API batch runner (`packages/evidence_core/llm_batch_runner.py` + `skills/evidence-lit-review/scripts/plan_extract_batches.py --run-api`)**:
  - 100% Python stdlib concurrent extraction driver (`urllib.request` + `concurrent.futures` + `sqlite3`, zero third-party SDKs and zero hardcoded model whitelist) supporting OpenAI-compatible `/chat/completions` (OpenAI, DeepSeek, Qwen/DashScope, SiliconFlow, OpenRouter, campus `vLLM`/`Ollama`/`SGLang`), native Gemini `generateContent`, and native Anthropic `/messages` with automatic `NO_PROXY` loopback bypass.
  - Enforces strict `batch_size=1` per-paper isolated clean context with a byte-stable system prefix (maximizing provider KV prefix caching and eliminating cross-paper homogeneous-key attention competition), content-addressed SQLite crash-resume checkpointing (`_batches/api_cache.sqlite3`), `--dry-run-cost` preflight estimation, `--max-papers` circuit breaking, `HTTP 429 Retry-After` backoff, and inline 21-column enum + 4-tier `numeric_grounding` validation with at most 1 deterministic self-repair retry (`_batches/api_ledger.json`).
- **Fourth core skill `skills/evidence-survey-architect` (Direction B — High-Density Survey & Cross-Page `longtable` Compiler, completing the 4-skill `ADR-01` matrix)**:
  - `scripts/init_survey.py`: Read-only `v3.x` upstream bus check seeding a 2-level primary taxonomy DAG and 100%-coverage `survey/paper_taxonomy_map.csv` from `evidence_matrix_by_route.csv` alongside `survey_metadata.json`, `notation_registry.json`, and `master_table_spec.json`.
  - `scripts/check_taxonomy_coverage.py`: `TaxoAdapt`-style multi-axis orthogonal taxonomy DAG verifier computing node densities $\rho(n)$ and unmapped residuals $\tilde{\rho}$, blocking cycles, unmapped `keep` studies, duplicate primary assignments, empty leaves, and non-keep orphans.
  - `scripts/check_notation_drift.py`: `MetaWriter`-style Discourse State Ledger compiling `survey/notation.tex` (`--emit-tex`) and scanning `.tex`/`.md` drafts (`--scan-drafts`) for missing header inclusion, inline macro redefinitions, forbidden raw ad-hoc symbols, and use-before-definition drift.
  - `scripts/gate.py`: Unified single-pause SHA-256 HITL architecture lock (`survey_architecture`) binding all 10 upstream CSVs plus `taxonomy_dag.json`, `paper_taxonomy_map.csv`, `notation_registry.json`, `notation.tex`, `master_table_spec.json`, and `gate_architecture_review.md`.
  - `scripts/compile_master_table.py`: Data-typesetting decoupled cross-page LaTeX `longtable` (`survey/master_comparison_table.tex`) and Chinese summary table (`survey/master_comparison_table_zh.md`) + zero-orphan `survey/survey.bib` compiler with atomic 3-pass sandbox `pdflatex`/`xelatex` + `bibtex` trial compilation (`--compile-check`, preserving existing `.tex` on failure and blocking undefined citations or `Overfull \hbox > 10pt`).
  - `scripts/survey_lint.py` & shared `packages/evidence_core/docx_ooxml.py`: Five-layer deterministic survey verifier (`--mode auto|latex-survey|zh-survey|both`, `--export-docx`, `--verify-xml`, `--strict`, `--blind-audit`) enforcing 100% `keep`-study taxonomy/table/prose/BibTeX closure, notation zero-drift, anti-laundry-list synthesis, 4-tier numeric grounding, and `GB/T 7714—2025` OOXML Word compliance.
- **Four-stage `tools/audit_gate.py` & Public Regression Benchmark v1.0 (`tools/run_benchmark.py` + `docs/BENCHMARK_V1.md`)**: Extended `--target` to `all|lit|exp|rw|survey` with 4-way SHA-256 continuity checks (`lit <-> exp <-> rw <-> survey`), upgraded `examples/showcase/toy_arxiv_rag_dg/` (`< 150 KB`) to all 4 stages, and added a `$0` reproducible benchmark covering 4-stage golden audit, 12 adversarial mutation traps, and a 100-paper local `http.server` `batch_size=1` crash-resume stress test.

### Fixed
- **Trailing table truncation in CARS Move-3 subsection checks (`skills/evidence-related-work/scripts/related_work_lint.py`)**: Added `_strip_trailing_tables()` so subsections followed by comparative Markdown or LaTeX tables still inspect the closing prose sentence for Move-3 contrastive wedges.
- **Narrow-column `longtable` cell wrapping (`skills/evidence-survey-architect/scripts/compile_master_table.py`)**: Added `\hspace{0pt}` to `p{...}` column specs plus CamelCase discretionary hyphens (`\-`) and `\_\allowbreak{}` break points so compound venue/metric tokens (such as `MetroAeroSpace` or `S_pose`) wrap cleanly with zero `Overfull \hbox > 10pt`.
- **Elsevier PDF colon-decimal indexing & Markdown math thousands separators (`packages/evidence_core/numeric_grounding.py`)**: Indexed source-side Elsevier/TeX math-font PDF decimal artifacts (e.g., `1:81 ± 2:45` → `1.81`, `2.45`) and normalized LaTeX math thousands separators (`$6{,}740$` → `6,740`) in Markdown candidate extraction.

## [4.1.0] - 2026-12-26

### Added
- **Second downstream skill `skills/evidence-related-work` (Direction A — CARS Anti-Strawman & Dual-Genre Related Work Compiler)**:
  - `scripts/init_related_work.py`: Read-only `v3.x` upstream bus validation with automatic bridging of locked `exp_plan/gates/exp_gate1.approval.json` into `related_work/our_method_brief.md` (or standalone mode via `--no-bridge-exp-plan`), scaffolding `rw_metadata.json`, `LECTOR`-style `reasoning_graph.json`, and 11-column CARS `positioning_matrix.csv`.
  - `scripts/gate.py`: Pre-gate Unused-Chunk Anti-Strawman scan across `_fulltext_cache/*.full.md`, human-readable `gate_outline_review.md` brief, and `>= 15s` cooldown + confirm-phrase SHA-256 outline lock (`related_work/gates/rw_outline.approval.json`) binding all 10 upstream CSVs plus bridged `exp_gate1.approval.json`.
  - `scripts/compile_bib_subset.py`: Zero-orphan LaTeX `\cite*` subset compiler blocking retracted/failed entries and unresolved `CiteAnchor` keys, with optional `--natbib`, `--emit-standalone` wrapper, and isolated sandbox `pdflatex`/`xelatex` + `bibtex` compile verification (`--compile-check`, checking undefined citations and `Overfull \hbox > 10pt`).
  - `scripts/export_docx_thesis.py`: Optional Layer-1 Pandoc conversion (native Word OMML equations) paired with a 100% stdlib OOXML post-processor and `--verify-xml` auditor enforcing `Times New Roman` + `宋体` dual fonts, `2`-character first-line indentation (`w:firstLineChars="200"`), and standard `1.5pt`/`0.75pt` three-line tables with repeating `w:tblHeader`.
  - `scripts/related_work_lint.py`: Five-layer deterministic & anti-strawman verifier (`--scan-unused-only`, `--mode auto|latex-paper|zh-thesis|both`, `--gbt-profile 2025|2015`, `--strict`, `--blind-audit`) enforcing citation closure, unused-chunk contradiction scanning, `CiteAnchor` abstention checks, anti-laundry-list syntax, Move-3 subsection closure, landmark coverage, zero-TOCTOU gate locks, and 4-tier numeric grounding on both `.tex` and `.md`.
- **Shared stdlib kernel promotions (`packages/evidence_core/`)**: Extracted `numeric_grounding.py` (extended with LaTeX `\cite*` prose cleaning and key parsing) and `bibtex_utils.py` into `packages/evidence_core/` and synced pure-text `_vendor/` copies across all three skills.
- **Three-stage cross-skill blind audit (`tools/audit_gate.py`)**: Extended `--target` to `all|lit|exp|rw` with end-to-end SHA-256 chain continuity auditing (`lit <-> exp <-> rw`), extended `examples/showcase/toy_arxiv_rag_dg/` with verified `related_work/` deliverables (`< 150 KB` total), and added `evals/evidence-related-work/evals.json` + `tests/test_related_work.py`.

## [4.0.0] - 2026-12-25

### Added
- **Multi-skill Monorepo architecture (`packages/evidence_core/`, `tools/`, `skills/*`)**: Extracted shared 100% Python stdlib primitives (`atomic_io.py`, `bus_schema.py`, `datapackage_v3.json`, `gate_lock.py`, `gbt7714.py`, `scholarly_api.py`) into `packages/evidence_core/` with pure-text LF-normalized vendoring into `skills/*/scripts/_vendor/evidence_core/` via `tools/vendor_sync.py` (preserving 100% standalone single-skill self-containment under `python -I`), single-source manifest generation (`VERSION.json` -> root Agent Plugins 1.0 `plugin.json` + `.claude-plugin/{plugin,marketplace}.json`) via `tools/sync_manifests.py`, and blank-context cross-skill auditing via `tools/audit_gate.py`.
- **First downstream skill `skills/evidence-exp-architect` (Direction C)**:
  - `scripts/init_exp_plan.py`: Read-only `v3.x` upstream bus compatibility check and `exp_plan/` scaffolding (`exp_metadata.json`, `human_prior.md`, `candidates.json`, 12-column `ablation_matrix.csv`, `gates/`).
  - `scripts/novelty_probe.py`: `ClaimNov` typed-claim decomposition (`Problem`, `Methodology`, `Resource`, `Result`) + dual-window anti-scoop retrieval (`0–6` months on arXiv & OpenReview; `6–24` months on OpenAlex with Crossref fallback), upstream corpus deduplication, and 4-axis Level 1–5 collision scoring (`exp_plan/novelty_audit.json`).
  - `scripts/gate.py` (`packages/evidence_core/gate_lock.py`): Cryptographic HITL state lock enforcing `>= 15s` cross-turn cooldown, researcher-chosen non-generic `--confirm-phrase` + concrete GPU/day/rationale bounds (or `--strict-tty` terminal mode), and zero-TOCTOU in-memory `SHA-256` verification over all 10 upstream CSV tables and stage inputs (`exp_gate1.approval.json`, `exp_gate2.approval.json`).
  - `scripts/bind_exp_logs.py`: Anti-`FABSCORE` deterministic log-to-table binder linking actual JSON/CSV run receipts by 64-hex `SHA-256` into `ablation_matrix.csv` and rendering Markdown/LaTeX tables (`--verify-only` supported).
  - `scripts/exp_plan_lint.py`: Seven-gate Fail-Closed deterministic linter supporting `--mode auto|latex-paper|zh-thesis|both`, `--strict`, and read-only `--blind-audit`.
- **Open-source governance, ADRs & offline public showcase**: Added `< 2 KB` `AGENTS.md` (`CLAUDE.md`), `CITATION.cff`, `Issue-First` `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`, `docs/adr/0001..0010-*.md`, `evals/evidence-exp-architect/evals.json`, and `< 150 KB` self-contained public arXiv showcase `examples/showcase/toy_arxiv_rag_dg/`.

### Changed
- **Repository layout relocation**: Moved upstream `evidence-lit-review` into `skills/evidence-lit-review/` and `evals/evidence-lit-review/evals.json` while keeping the `v3.0` 10-table project directory schema 100% unchanged and backward-compatible with all `v3.0`–`v3.3.1` projects.

## [3.3.1] - 2026-12-25

### Fixed
- **GB/T 7714—2025 published venue precedence (`scripts/sync_derived.py`)**: Prioritized formal `document_type` / `venue_type` (`journal` → `[J/OL]`, `conference` → `[C/OL]`, `thesis` → `[D/OL]`, `book` → `[M/OL]`) over co-existing historical `arxiv_id` values so peer-reviewed papers retaining an arXiv ID are no longer mistagged as `[PP/OL]`.
- **Domain-entity PRISMA exemption & Markdown `#` heading normalization (`scripts/review_lint.py`)**: Exempted domain-specific `PRISMA` mission/satellite/imagery entities (e.g., `PRISMA25`, `PRISMA satellite`, `PRISMA 真实在轨影像`) from false systematic-review claim errors while preserving strict catching of unnegated PRISMA systematic-review claims; stripped leading Markdown `#` markers when matching `claim_registry.csv` `draft_section` values against `review_draft.md` headings.
- **Hex-hash noise masking, leading-dot decimals & PDF-glued percentages (`scripts/verify_numeric_grounding.py`)**: Masked 7–40 character alphanumeric hex hashes (e.g., Git commits) from candidate extraction, supported leading-dot decimals (`.120` ↔ `0.120`) in both source indexing and claim extraction, and extracted PDF-glued percentages (`of34.7%overthe`).
- **Multi-column IEEE/AIAA PDF section splitting (`scripts/fetch_open_fulltext.py`)**: Extended `PDF_HEADING_RE` with Roman-numeral and lettered IEEE/AIAA headings (`I. INTRODUCTION`, `II. METHODOLOGY`, `A. Ablation`) and split PDF text into role-classifiable heading sections whenever `>= 2` headings are detected (falling back to `Page N` otherwise).
- **OpenAlex `--sort citations` relevance guardrail (`scripts/lit_search.py`)**: Fetched a relevance-ranked pool (`min(100, max(25, max_results * 3))`) before re-sorting locally by `cited_by_count`, preventing broad queries from pulling unrelated ultra-high-citation papers.

### Changed
- **Standard project input card template (`README.md`, `README.zh-CN.md`)**: Upgraded the Quick Start prompt card to surface optional `v3.3` fields (core research questions, pilot size, mandatory sentinels, local materials, bibliography style, and downstream goal).

## [3.3.0] - 2026-12-25

### Added
- **Windows-safe encoding-aware atomic I/O & self-contained Frictionless bus contract (`scripts/atomic_io.py`, `scripts/datapackage_v3.json`)**: Implements 4-stage durable writes (`flush + os.fsync + SHA-256 readback + os.replace` with Windows `PermissionError` retry/backoff and `.tmp` cleanup), preserves `utf-8-sig` BOM for `.csv` files (Windows Excel safe) and BOM-free `utf-8` for JSON/Markdown/BibTeX, logs writes to `.evidence_state/journal.jsonl`, supports `utf-8-sig -> utf-8 -> gb18030` decoding fallback for CNKI exports, and emits `<project_dir>/datapackage.json` during `init_review_project.py`, `sync_derived.py`, and `migrate_v2_to_v3.py`.
- **GB/T 7714—2025 / 2015 cross-table bibliography rendering (`scripts/sync_derived.py --bib-style`)**: Adds `--bib-style auto|gbt7714-2025|gbt7714-2015|apa` (auto-selecting `gbt7714-2025` for Chinese drafts and `apa` for English) using cross-table joins on `screening.csv` and `bibliometrics.csv` without adding columns to `reference_map.csv` (Title Case foreign surnames like `Einstein A`, `[PP/OL]` preprints, `[DS/OL]` datasets, `[D]`/`[D/OL]` theses, online-only `[YYYY-MM-DD]` citation dates, and CSTR/DOI PIDs).
- **CNKI `doi.org` / CSTR verification waterfall & Chinese PDF full-text support (`scripts/verify_citations.py`, `scripts/fetch_open_fulltext.py`)**: Cascades publisher DOIs through `Crossref -> OpenAlex -> doi.org CSL-JSON/HTML/Handle API` and resolves CSTR persistent identifiers (`CSTR:` prefix or `cstr.cn` URL) without extra CSV columns; reports JS/login-gated handles honestly as `handle_resolved_title_unverified` (`warning` in `review_lint.py` rather than false `not_found`); adds Chinese academic PDF heading/table/figure & role-adaptive section regexes plus `missing_fulltext_manifest.csv` for legal BYOP institutional PDF retrieval.
- **Co-citation expansion & ARISMA sentinel recall check (`scripts/lit_search.py`)**: Adds `--co-citation` (`--min-co-citations`, logging `search_method = "co_citation"`) and `--sentinel-dois` (`--fail-on-missing-sentinels`) for foundational recall verification.
- **Consolidated cold-start status & environment doctor (`scripts/review_status.py`) + blank-context `--blind-audit` (`scripts/review_lint.py`)**: Provides 30-second cold-start project orientation JSON (`<project_dir>`) and zero-cost environment diagnostics (`--doctor [--check-network]`), plus read-only `--blind-audit` mode emitting on-disk `SHA-256` artifact hashes and rule-stripped findings.
- **Tier-0 contract & isolation CI gates (`tests/test_skill_spec.py`, `tests/test_scripts.py`)**: Verifies all 11 CLI scripts under `python -I --help`, enforces bidirectional `scripts-cli.md` ↔ `argparse` flag parity, checks `datapackage_v3.json` ↔ `schema.py` alignment, enforces dual-zone `SKILL.md` description budgets (`220–420` chars, zero `< >`, `<= 80` lines), checks bilingual `README` sync, and adds 20+ regression/mutation tests.

### Changed
- **AI disclosure alignment (`scripts/schema.py`, `scripts/review_lint.py`, `SKILL.md`, `references/*`)**: Aligns default disclosure metadata and templates with **Cochrane RAISE 2026 / PRISMA-AI** and 5-element audit retention (following PRISMA Executive Committee's non-endorsement of `PRISMA-trAIce`), while preserving full backward compatibility for archived `PRISMA-trAIce` reviews.
- **`SKILL.md` dual-zone description slimming**: Tightened `description` from 836 to 400 characters with front-loaded bilingual triggers inside the first 160 characters and zero `< >` angle brackets while keeping `SKILL.md` strictly `<= 80` lines.

### Fixed
- **CJK title & author stripping in `scripts/verify_citations.py`**: Fixed `normalize_text()` and `first_author_surname()` so Chinese paper titles and author names are preserved (`\u4e00-\u9fff` + `NFKD`) rather than stripped to empty strings (`title_similarity == 0.0`).
- **False-positive `SYS_CLAIM_RE` block on `PRISMA-AI` in `scripts/review_lint.py`**: Expanded the negative lookahead from `(?!-traice\b)` to `(?!-(?:traice|ai)\b)` so citing `PRISMA-AI` in disclosure prose no longer triggers a false systematic-review claim error.
- **Isolated Python (`python -I`) imports across all CLI scripts**: Added explicit parent-directory `sys.path` guards to all 11 CLI scripts and loopback `NO_PROXY` protection for local endpoints.

## [3.2.0] - 2026-12-22

### Added
- **Dual-tier lossless + role-adaptive full-text caching & on-demand section drill-down (`scripts/fetch_open_fulltext.py`)**: Writes both a 100% lossless full-text archive (`_fulltext_cache/<record_id>.full.md`, zero table or section truncation) and a role-adaptive working card (`_fulltext_cache/<record_id>.md`, keeping tables intact with `12,000` chars for method/experiment/ablation/limitation sections, `1,800` chars for intro/related work, and `4,000` chars for standard sections, plus `--uniform-budget` opt-out); adds actionable `--show-section "<regex>"` drill-down hints and lossless section printout to stdout.
- **Deterministic 4-tier numeric grounding verifier (`scripts/verify_numeric_grounding.py` + `scripts/review_lint.py` Section 14)**: Cross-checks empirical metrics across `evidence_table.csv` (`outcomes`, `key_findings`, `citable_claim`), non-coverage `claim_registry.csv` claims, and empirical `[N]`-cited sentences in `review_draft.md` against `_fulltext_cache/<record_id>.full.md`, filtering non-metric noise (years, locators, model/benchmark identifiers, small structural counts) and verifying across `exact`, `scaled_percent` (`92% ↔ 0.92`), `rounded`, and local-block `derived_delta_or_ratio` tiers; writes `numeric_grounding_report.json` (auto-surfaced as `warning` in `review_lint.py`; exits `1` only with `--fail-on-ungrounded`).
- **Cross-host Map-Reduce batch planner, merger & 5-axis drift auditor (`scripts/plan_extract_batches.py` + `references/map-reduce-protocol.md`)**: Stratifies `>= 10`-paper reviews (or `--unextracted-only` incremental cohorts) by `(document_type, year)` into balanced 3–5 paper briefs and a backend-agnostic `_batches/batch_plan.json` task descriptor (ready for host subagents, sequential loops, and future external API batch runners); `--merge` upserts batch JSON outputs into `evidence_table.csv` via `upsert_records.upsert_table()` and writes `_batches/batch_drift_report.json` auditing missing extractions, route vocabulary drift/near-duplicates, cross-batch quality skew, late-batch depth fatigue, and truncated-section blind citations.

## [3.1.1] - 2026-12-22

### Added
- **Non-arXiv paywalled DOI official abstract fallback (`scripts/fetch_open_fulltext.py`)**: Records carrying a publisher DOI without an `arxiv_id` or open PDF now automatically query Crossref (stripping JATS XML tags) and OpenAlex (`abstract_inverted_index`) to generate `_fulltext_cache/<record_id>.md` cards with `source_mode: "doi_abstract"` and `suggested_full_text_status: "abstract_only"`.
- **Incremental scoping & window-boundary flag for `--upgrade-preprints` (`scripts/lit_search.py`)**: Added `--only-kept` and `--records R01,R15` flags to avoid rescanning excluded historical preprints during incremental updates, and added `"outside_window": true` annotations when an upgraded formal publication year falls outside the project's `[start_year, end_year]` window.
- **Bilingual open-source documentation (`README.md` + `README.zh-CN.md`)**: Upgraded root `README.md` to international English with GitHub Actions CI badges, Mermaid architecture diagram, and verified `v2.1 → v3.1` blind-test benchmark table, paired with a synchronized `README.zh-CN.md`.

### Fixed
- **LaTeXML arXiv HTML table-caption off-by-one bug (`scripts/fetch_open_fulltext.py`)**: Scoped `<figcaption>` capture to per-`<figure class="ltx_table">` stack frames (`table_start_idx` + `captions`) and bound captions on `</figure>` close, preventing multi-table or bottom-captioned LaTeXML papers from shifting captions onto adjacent tables.
- **Venue classification & OpenAlex duplicate venue cleanup (`scripts/sync_derived.py`, `scripts/lit_search.py`, `scripts/schema.py`)**: Prioritized explicit `journal` document types (and `Proceedings of the ACM on ...` / `Proceedings of the IEEE`) over generic `"proceedings"` substrings so PACM journals are classified as `journal`; folded duplicated OpenAlex `"X - X"` / trailing `/Proceedings` venue strings; added full names `Conference on Robot Learning` (CoRL) and `Robotics: Science and Systems` (RSS) to `CCF-B` rules.

## [3.1.0] - 2026-12-22

### Added
- **Stdlib-first open full-text & Markdown table extractor (`scripts/fetch_open_fulltext.py`)**: Fetches kept or selected papers through a zero-dependency-first cascade (local `--local-pdf-dir` → official `arxiv.org/html/<id>` parsed via stdlib `HTMLParser` into section outlines, Markdown tables, figure captions, and bounded excerpts → open PDFs via optional installed `pymupdf`/`pypdf`/`PyPDF2`/`pdfplumber` → arXiv API abstract/comment fallback), writing structured evidence cards to `_fulltext_cache/<record_id>.md` + `manifest.json` with optional `--update-screening-status`.
- **Schema-validated JSON/JSONL incremental CSV upsert CLI (`scripts/upsert_records.py`)**: Safely inserts or partially patches any of the 10 `v3.0` CSV tables by canonical primary key from JSON, JSONL, or `--stdin`, blocking column-name typos, validating controlled-vocabulary enums (`--strict-enums`), supporting `--dry-run`, and writing canonical UTF-8-BOM (`utf-8-sig`) CSVs across Windows/macOS/Linux.
- **Batch preprint-to-published upgrade (`scripts/lit_search.py --upgrade-preprints`)**: Scans preprint rows in `screening.csv` against OpenAlex (with automatic Crossref fallback on `429`), upgrades verified peer-reviewed conference/journal matches (`>=0.92` title similarity + author surname overlap) in place while preserving `record_id`, `arxiv_id`, `final_decision`, and `full_text_status`, and supports `--dry-run` preview.

## [3.0.1] - 2026-12-21

### Fixed
- **Bare arXiv ID snowballing & seed similarity guard (`scripts/lit_search.py`)**: `resolve_seed_to_openalex_work()` now natively recognizes bare arXiv IDs (e.g. `2405.14831`) and `arxiv.org` URLs via `ARXIV_ID_RE` mapping to `10.48550/arXiv.<id>`, stops explicit identifiers from silently falling through to fuzzy full-text search, and requires `>=0.85` normalized title similarity on title-search seed lookups.
- **Publisher DOI verification priority (`scripts/verify_citations.py`)**: Records carrying both a non-arXiv publisher DOI and an `arxiv_id` now verify the publisher DOI first via Crossref + OpenAlex batch lookup rather than bypassing Crossref through the `arxiv_id` branch, preventing hallucinated publisher DOIs from passing on a valid preprint ID.
- **arXiv title-query cleanup & OpenAlex venue casing (`scripts/lit_search.py`)**: `build_arxiv_search_query()` strips trailing punctuation (`:;,!?`) and omits lowercase English stopwords (`and`, `of`, `for`, `in`, `the`, etc.) while keeping uppercase boolean operators (`AND`, `OR`, `ANDNOT`), fixing zero-hit full-title arXiv lookups; `parse_openalex_work()` title-cases all-lowercase OpenAlex venue strings.
- **All-`strong` `sensitivity_without_partial` exemption (`scripts/review_lint.py`)**: Uniform `sensitivity_without_partial` text across `>=3` claims is now only flagged when the project actually contains at least one `partial` study (`actual_partial > 0`).

## [3.0.0] - 2026-12-21

### Added
- **Stdlib-only academic search, citation snowballing & bibliometrics engine (`scripts/lit_search.py`)**: Batch-queries OpenAlex, Crossref (including automatic fallback on keyless OpenAlex `429`), arXiv Atom API (with boolean/quoted/parenthesized query parsing), and optional Semantic Scholar (`S2_API_KEY` or polite keyless mode); performs backward (`referenced_works` + Crossref reference-graph fallback) and forward (`cites:<WorkID>`) citation graph snowballing (`--snowball-from`); deduplicates across 4 tiers (DOI, base `arxiv_id`, `openreview_id`, and `>=0.92` normalized title similarity) while automatically upgrading unfinalized `preprint` rows in place when peer-reviewed versions arrive; auto-excludes retracted/withdrawn works in Pass B; and enriches `bibliometrics.csv` (`--enrich-bibliometrics`) with live OpenAlex/Crossref citation counts plus precision-filtered main-track CCF conference tiers (`CCF-A` / `CCF-B` / `CCF-C`).
- **One-command lossless `v2.x` → `v3.0` migrator (`scripts/migrate_v2_to_v3.py`)**: Backfills `screening.csv` from `v2` `evidence_table.csv`, extracts `arxiv_id` and `openreview_id`, slims `evidence_table.csv` to 21 analytical columns, upgrades `search_log.csv` / `comparison_matrix.csv` / `bibliometrics.csv`, removes obsolete `claim_confidence.csv`, normalizes legacy enums (`higher` → `high`, `partial_dependency=moderate` → `medium`), injects `schema_version: "3.0"` and `ai_assistance_disclosure`, and re-syncs derived artifacts.
- **Cochrane-RAISE / PRISMA-trAIce AI transparency disclosure & hardened `--strict` lint gate**: `init_review_project.py` (`--ai-model`) seeds `ai_assistance_disclosure` in `metadata.json` (`human_verification_status: "pending"` by default) and Section `2.1` in `review_draft.md`; deterministic scripts auto-register in `verification_tools_run`; `review_lint.py` guards against domain-keyword spoofing and stub `model_or_agent` values, cross-checks unresolved `citation_verification_report.json` hard failures on kept records, warns on GRADE certainty inversions (`low`/`unclear` quality claiming `high` confidence) and backtick-wrapped prose citations, and under `--strict` upgrades missing disclosures and post-sync `reference_map` / `metadata` drift to `error`.
- **First-class `arxiv_id`, `openreview_id`, and `search_method` support**: Added `arxiv_id` and `openreview_id` across `screening.csv`, `reference_map.csv`, `sync_derived.py` (`eprint` / `archivePrefix = {arXiv}` round-trip), `verify_citations.py` (including Crossref bibliographic title fallback on OpenAlex `429` plus OpenReview Notes API v2 fallback), and `review_lint.py` (format + anti-double-counting checks); added `search_method` to `search_log.csv`.
- **Scholarly MCP routing guide (`references/mcp-integration.md`) & benchmark suite (`evals/evals.json`)**: Added a 30-case bilingual trigger routing benchmark plus 4 end-to-end execution contract evaluations and an operational guide for bridging `openalex`, `semantic-scholar`, `crossref`, and `zotero` MCP servers with the built-in CLI tools.

### Changed
- **Official package rename**: Renamed skill identifier from `lit-review-v2` to **`evidence-lit-review`** (`$evidence-lit-review`, `display_name: "Evidence Lit Review"`).
- **Normalized 10-table `v3.0` schema (`scripts/schema.py`)**: Established `screening.csv` as the single source of bibliographic truth, reducing `evidence_table.csv` from 28 to 21 pure analytical columns (eliminating per-paper duplicate bibliographic copying and cross-table drift), dropping `study_id` from `bibliometrics.csv`, generalizing `comparison_matrix.csv` (`split_or_design`, `protocol_or_regime`), and auto-initializing `bibliometrics.csv` baseline rows + CCF tiers during `sync_derived.py`.

### Removed
- **Breaking schema cleanup**: Removed redundant derived table `claim_confidence.csv`, removed the 7 duplicate bibliographic columns from `evidence_table.csv`, and removed `v2` legacy enum aliases (`higher`, and `moderate` in `partial_dependency`). Use `scripts/migrate_v2_to_v3.py` to upgrade `v2.x` review directories.

## [2.2.0] - 2026-12-21

### Added
- **Zero-dependency scholarly citation verifier (`scripts/verify_citations.py`)**: Cascades across Crossref DOI lookup, arXiv Atom API, and OpenAlex batch/title search (with polite-pool `--mailto` headers and 429/5xx exponential backoff) to flag retracted/withdrawn papers, chimeric title mismatches, year drift, and non-existent citations in `citation_verification_report.json`.
- **BibTeX & CSL-JSON round-trip support (`scripts/sync_derived.py`)**: Automatically exports `references.bib` and `references.csl.json` from `reference_map.csv` / `cite_key` (opt-out via `--no-bib-export`) and supports deduplicated seed ingestion from existing `.bib` files via `--import-bib <file.bib>`.
- **12 adversarial lint regression tests + offline API mock tests (`tests/test_scripts.py`)**: Seals all 12 red-team bypass vectors (`V01`–`V12`) and validates `verify_citations.py`, BibTeX export/import, and default `review_type` behavior without external network calls in CI.

### Changed
- **Hardened `scripts/review_lint.py` against second-order bypasses**:
  - Cross-checks `screening.full_text_status` against `evidence_table.evidence_strength == "strong"` and detects Chinese abstract/metadata locators as well as vague `strong` locators lacking concrete full-text anchors.
  - Flags empty `claim_registry.csv` on populated multi-study reviews and empty `comparison_matrix.csv` + `conflict_matrix.csv` on `>=3`-study reviews.
  - Upgrades anti-boilerplate checks to catch pairwise column cloning (`>=0.90` similarity or prefix-stripped equality), majority-column repetition (`>=75%`), near-collinear strength–quality mappings (`>=83%`), and stub tokens (`-`, `N/A`, placeholder abbreviations, `See paper`).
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
