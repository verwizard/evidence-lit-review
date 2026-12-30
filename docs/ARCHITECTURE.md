# Architecture & Security Boundaries (`evidence-research-skills v4.2.0`)

## 1. Layered Design & Bitter-Lesson Durability

`evidence-research-skills` allocates ~80% of its engineering surface to **deterministic stdlib infrastructure and cryptographic truth ledgers** that compound in value as foundation models improve, while keeping all four procedural `SKILL.md` files ultra-compact (`<= 80` lines):

- **Layer 0 (100% Python Stdlib Core)**: Encoding-aware atomic file I/O (`utf-8-sig` BOM for CSVs, UTF-8 no-BOM for JSON/Markdown/BibTeX, Windows `PermissionError` retry/backoff, `.evidence_state/journal.jsonl`), Frictionless Data Package v2 bus contract (`datapackage_v3.json`), multi-source scholarly queries & bilingual verification (`Crossref -> OpenAlex -> doi.org -> CSTR -> arXiv -> OpenReview`), 4-tier numeric grounding (`Markdown [N]` + `LaTeX \cite*{key}`), `GB/T 7714—2025` cross-table rendering, `bibtex_utils` zero-orphan subsetting, `ClaimNov` dual-window anti-scoop probing, Unused-Chunk Anti-Strawman scanning, `TaxoAdapt` 100%-coverage taxonomy DAGs, `notation.tex` drift ledgers, cross-page LaTeX `longtable` compilers, OOXML three-line-table post-processing (`docx_ooxml.py`), and SHA-256 HITL cooldown gate locks.
- **Layer 1 (Optional Local Document & Typesetting Engines)**: Auto-detected local PDF text extractors (`pymupdf` / `pypdf` / `PyPDF2` / `pdfplumber`), optional Pandoc for native Word OMML equations (`export_docx_thesis.py`, `survey_lint.py --export-docx`), and optional `pdflatex`/`xelatex` + `bibtex` for isolated sandbox compilation (`compile_bib_subset.py --compile-check`, `compile_master_table.py --compile-check`). Core workflows degrade cleanly when optional binaries are absent.
- **Layer 2 (Optional Scholarly Connectors)**: Host scholarly MCP tools and Zotero/Better BibTeX `.bib` (`UTF-8` and `GB18030`) seed imports (`NO_PROXY` loopback-safe).
- **Layer 3 (Optional High-Throughput Single-Paper Batch API Engine)**: 100% stdlib `llm_batch_runner.py` (`plan_extract_batches.py --run-api`) supporting OpenAI-compatible `/chat/completions`, Gemini `generateContent`, and Anthropic `/messages` with strict `batch_size=1` per-paper clean context, content-addressed `sqlite3` crash-resume caching (`_batches/api_cache.sqlite3`), `--dry-run-cost` preflight, and inline deterministic numeric-grounding self-repair.

## 2. File-System Evidence Bus & Four Control-Plane Invariants

Each research project directory `<project_dir>/` acts as the sole cross-session, cross-skill state carrier (physically isolated from host implicit memory):

1. **Direction Lock**: Downstream skills (`evidence-exp-architect`, `evidence-related-work`, and `evidence-survey-architect`) mount the upstream 10-table `v3.0` bus **strictly read-only**. `gate_lock.verify_upstream_gates()` reads every bound file once into memory (zero TOCTOU) and verifies 64-hex SHA-256 equality against `exp_gate1.approval.json`, `rw_outline.approval.json`, and `survey_architecture.approval.json`; `tools/audit_gate.py --target all --strict` verifies 4-way hash continuity (`lit <-> exp <-> rw <-> survey`).
2. **Evidence Monotonicity**: Assigned `[N]` reference numbers (`reference_map.csv`), `search_log.csv` entries, `novelty_audit.json` raw hits, `unused_chunk_scan_report.json` findings, and MVE probe receipts are append-only or explicitly status-tagged—never silently deleted to fit a narrative.
3. **Gate-Bounded Admission**: Empirical claims require full-text locators, verified citations, grounded numbers, acknowledged anti-strawman boundaries, zero notation drift, and valid human gate locks (`>= 15s` cross-turn cooldown + non-stub researcher confirmation phrase, or `--strict-tty`).
4. **Blocker Conservation**: Paywalled missing full texts (`missing_fulltext_manifest.csv`), CNKI landing-page handle checks (`handle_resolved_title_unverified`), unresolved `CiteAnchor` keys (`abstention_items`), quarantined API rows (`needs_human_review`), and Level 1–2 anti-scoop collisions remain explicit structured artifacts until resolved by the human researcher.

## 3. Standalone vs. Suite Packaging

- **Single Source of Truth**: Shared stdlib modules live in `packages/evidence_core/` (`11` files).
- **Pure-Text Vendoring**: `tools/vendor_sync.py` synchronizes deterministic LF-normalized copies into `skills/*/scripts/_vendor/evidence_core/` with `VENDOR_MANIFEST.json` SHA-256 verification, so single-skill installations (`npx skills`, `gh skill`, ZIP upload) work 100% standalone with zero symlinks or binary archives.
- **Dual Ecosystem Manifests & Reproducible Benchmark**: `tools/sync_manifests.py` generates root `plugin.json` (Agent Plugins 1.0) and `.claude-plugin/{plugin,marketplace}.json` from `VERSION.json`, and `tools/run_benchmark.py` executes the zero-cost 4-stage + 12-mutation + 100-paper crash-resume Regression Benchmark (`docs/BENCHMARK_V1.md`).
