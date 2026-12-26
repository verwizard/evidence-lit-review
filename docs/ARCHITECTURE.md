# Architecture & Security Boundaries (`evidence-research-skills v4.0.0`)

## 1. Layered Design & Bitter-Lesson Durability

`evidence-research-skills` allocates ~80% of its engineering surface to **deterministic stdlib infrastructure and cryptographic truth ledgers** that compound in value as foundation models improve, while keeping procedural `SKILL.md` files ultra-compact (`<= 80` lines):

- **Layer 0 (100% Python Stdlib Core)**: Encoding-aware atomic file I/O (`utf-8-sig` BOM for CSVs, UTF-8 no-BOM for JSON/Markdown/BibTeX, Windows `PermissionError` retry/backoff, `.evidence_state/journal.jsonl`), Frictionless Data Package v2 bus contract (`datapackage_v3.json`), multi-source scholarly queries & bilingual verification (`Crossref -> OpenAlex -> doi.org -> CSTR -> arXiv -> OpenReview`), 4-tier numeric grounding, `GB/T 7714—2025` cross-table rendering, `ClaimNov` dual-window anti-scoop probing, and SHA-256 HITL cooldown gate locks.
- **Layer 1 (Optional Local Document Engines)**: Auto-detected local PDF text extractors (`pymupdf` / `pypdf` / `PyPDF2` / `pdfplumber`) when parsing standalone PDFs; core workflows degrade gracefully to arXiv HTML and official DOI abstracts when absent.
- **Layer 2 (Optional Scholarly Connectors)**: Host scholarly MCP tools and Zotero/Better BibTeX `.bib` (`UTF-8` and `GB18030`) seed imports (`NO_PROXY` loopback-safe).
- **Layer 3 (Planned `v4.2+` High-Throughput Batch Runner & Survey Architect)**: Backend-agnostic `_batches/batch_plan.json` contract ready for `batch_size=1` single-paper isolated API execution.

## 2. File-System Evidence Bus & Four Control-Plane Invariants

Each research project directory `<project_dir>/` acts as the sole cross-session, cross-skill state carrier (physically isolated from host implicit memory):

1. **Direction Lock**: Downstream skills (`evidence-exp-architect`, and future `evidence-related-work` / `evidence-survey-architect`) mount the upstream 10-table `v3.0` bus **strictly read-only**. `gate_lock.verify_upstream_gates()` reads every bound file once into memory (zero TOCTOU) and verifies 64-hex SHA-256 equality against `exp_gate1.approval.json`; a 1-byte post-approval edit halts downstream linting immediately (`exit 2`).
2. **Evidence Monotonicity**: Assigned `[N]` reference numbers (`reference_map.csv`), `search_log.csv` entries, `novelty_audit.json` raw hits, and MVE probe receipts are append-only or explicitly status-tagged—never silently deleted to fit a narrative.
3. **Gate-Bounded Admission**: Empirical claims require full-text locators, verified citations, grounded numbers, and valid human gate locks (`>= 15s` cross-turn cooldown + non-stub researcher confirmation phrase & hardware bounds, or `--strict-tty` terminal execution).
4. **Blocker Conservation**: Paywalled missing full texts (`missing_fulltext_manifest.csv`), CNKI landing-page handle checks (`handle_resolved_title_unverified`), and Level 1–2 anti-scoop collisions (`pivot_required: true`) remain explicit structured artifacts until resolved by the human researcher.

## 3. Standalone vs. Suite Packaging

- **Single Source of Truth**: Shared stdlib modules live in `packages/evidence_core/`.
- **Pure-Text Vendoring**: `tools/vendor_sync.py` synchronizes deterministic LF-normalized copies into `skills/*/scripts/_vendor/evidence_core/` with `VENDOR_MANIFEST.json` SHA-256 verification, so single-skill installations (`npx skills`, `gh skill`, ZIP upload) work 100% standalone with zero symlinks or binary archives.
- **Dual Ecosystem Manifests**: `tools/sync_manifests.py` generates root `plugin.json` (Agent Plugins 1.0) and `.claude-plugin/{plugin,marketplace}.json` (explicit skill paths preventing double-scan collisions) from `VERSION.json`.
