# Evidence Research Skills (`v4.2.1`)

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml"><img src="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml/badge.svg" alt="Tests CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.8%E2%80%933.12%20(stdlib--only)-brightgreen.svg" alt="Python 3.8-3.12 stdlib-only">
  <img src="https://img.shields.io/badge/Agent%20Skills%20%26%20Plugins-v4.2.1-purple.svg" alt="Agent Skills v4.2.1">
</p>

**`evidence-research-skills`** (evolved from `evidence-lit-review`) is an open-standard, **100% Python standard-library** Agent Skill suite for **anti-hallucination literature synthesis, falsifiable experiment design, CARS anti-strawman Related Work compilation, and multi-axis Survey architecture**. It runs natively across **Codex**, **Antigravity**, **Claude Code**, and **Cursor / Grok Build**, supporting both single-skill standalone installation and full plugin installation.

## Positioning & Academic Integrity Boundaries

- **Deterministic truth ledgers over prompt ceremony**: Every quantitative claim across reviews, Related Work sections, and full Surveys is grounded deterministically against lossless full-text caches (`_fulltext_cache/*.full.md`), citations and retractions are verified against live scholarly APIs (`Crossref`, `OpenAlex`, `doi.org`, `CSTR`, `arXiv`, `OpenReview`), uncited limitation/ablation/appendix sections are scanned to prevent strawman attacks, mathematical macros are checked for zero cross-section drift, and downstream stages are cryptographically locked to the upstream 10-table `v3.0` CSV bus via zero-TOCTOU `SHA-256` gates.
- **Human research sovereignty**: AI assistance is disclosed transparently in alignment with **Cochrane RAISE 2026** and **PRISMA-AI** guidance (`human_verification_status: "pending"` until human review). Experiment selection (`exp_gate1`), Related Work outlines (`rw_outline`), and Survey architectures (`survey_architecture`) all enforce a cross-turn `>= 15s` cooldown + researcher-chosen confirmation phrase (or `--strict-tty`).
- **Layered optional extensibility**: Layer-0 core scripts and the optional Layer-3 `batch_size=1` HTTP/SQLite batch runner (`plan_extract_batches.py --run-api`) use zero mandatory third-party packages (`Python 3.8–3.12`, `python -I` isolated-mode safe); optional Layer-1 binaries (`pymupdf`/`pypdf`/`pdfplumber`, `pandoc` for native OMML `.docx`, and `pdflatex`/`xelatex` + `bibtex` for sandbox TeX checks) degrade cleanly when absent.

---

## Complete Four-Skill Matrix (`v4.2.0`)

```mermaid
flowchart LR
    subgraph Up["1. skills/evidence-lit-review (Upstream Evidence Compiler)"]
        L1["lit_search.py / fetch_open_fulltext.py<br/>+ Optional Layer-3 batch_size=1 --run-api"] --> L2["10-Table v3.0 CSV Bus + verify_numeric_grounding.py<br/>verify_citations.py + review_lint.py --blind-audit"]
    end

    subgraph DownC["2. skills/evidence-exp-architect (Direction C: Experiment Architect)"]
        C1["human_prior.md + novelty_probe.py<br/>ClaimNov 0-6m + 6-24m Anti-Scoop"] --> C2["gate.py (exp_gate1) + mve_preregistration.md<br/>bind_exp_logs.py + exp_plan_lint.py --strict"]
    end

    subgraph DownA["3. skills/evidence-related-work (Direction A: Related Work Compiler)"]
        A1["init_related_work.py + positioning_matrix.csv<br/>Unused-Chunk Anti-Strawman Scan"] --> A2["gate.py (rw_outline) + compile_bib_subset.py<br/>export_docx_thesis.py + related_work_lint.py --strict"]
    end

    subgraph DownB["4. skills/evidence-survey-architect (Direction B: Survey Architect)"]
        B1["init_survey.py + check_taxonomy_coverage.py<br/>+ check_notation_drift.py (notation.tex)"] --> B2["gate.py (survey_architecture) + compile_master_table.py<br/>Cross-page longtable + survey_lint.py --strict"]
    end

    L2 ==>|"Read-only SHA-256 Bus"| C1
    L2 ==>|"Read-only SHA-256 Bus"| A1
    L2 ==>|"Read-only SHA-256 Bus"| B1
    C2 -.->|"Auto-bridge locked Hxx"| A1
```

| Skill | Path | Purpose | Do Not Use For |
| :--- | :--- | :--- | :--- |
| **`evidence-lit-review`** | `skills/evidence-lit-review` | Multi-source search, snowballing, co-citation, two-stage screening, dual-tier full-text extraction, optional `batch_size=1` `--run-api` SQLite extraction, 10-table `v3.0` CSV bus, CNKI/CSTR/Crossref verification, 4-tier numeric grounding, `GB/T 7714—2025` / BibTeX export | Single-paper notes, brief Q&A, statistical meta-analysis pooling, or unprotocolled PRISMA claims |
| **`evidence-exp-architect`** | `skills/evidence-exp-architect` | Consumes a verified `v3.x` review bus read-only to build formula/code-anchored orthogonal hypotheses, `ClaimNov` dual-window anti-scoop audits, SHA-256 HITL locks, 48h MVE preregistrations, log-bound ablation tables, and English/Chinese proposals | Ad-hoc brainstorming without an upstream bus, literature search from scratch, or prose `Related Work` drafting |
| **`evidence-related-work`** | `skills/evidence-related-work` | Consumes a verified `v3.x` bus (auto-bridging locked `exp_plan/` when present) to build `LECTOR` reasoning graphs, CARS positioning matrices, pre-gate Unused-Chunk Anti-Strawman scans, zero-orphan `.tex`/`.bib` drafts, and `GB/T 7714—2025` Chinese `.md`/`.docx` chapters | Raw literature search from scratch, experiment/ablation planning, or full field-wide Survey `longtable` compilation |
| **`evidence-survey-architect`** | `skills/evidence-survey-architect` | Consumes a verified `v3.x` bus read-only to compile 100%-coverage `TaxoAdapt` multi-axis taxonomy DAGs, unified `notation.tex` mathematical macro ledgers, atomic cross-page LaTeX `longtable` comparisons, and dual-genre Survey `.tex`/`.bib` & `GB/T 7714—2025` `.md`/`.docx` chapters | Raw literature search from scratch, 48h experiment design, or short 1–2 page paper-specific `Related Work` sections |

---

## 30-Second Offline Dry-Run & Reproducible Benchmark (`$0` API Cost)

Clone the repository and run the 4-stage blank-context blind audit (`lit` + `exp` + `rw` + `survey`) on the bundled public arXiv showcase (`examples/showcase/toy_arxiv_rag_dg`, `< 150 KB`) plus the 100-paper crash-resume Regression Benchmark (`docs/BENCHMARK_V1.md`):

```bash
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
python -I tools/run_benchmark.py --papers 100
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Installation (Standalone Single Skill or Full Plugin)

Every skill in `skills/<skill-name>/` carries a vendored pure-text copy of `evidence_core` (`scripts/_vendor/evidence_core/`), so you can install **any single skill standalone** or install the **entire repository** as a plugin (`plugin.json` + `.claude-plugin/`).

### Option A: Install Individual Skills (`npx skills` / Manual Copy)

```bash
npx skills add verwizard/evidence-research-skills --skill evidence-lit-review
npx skills add verwizard/evidence-research-skills --skill evidence-exp-architect
npx skills add verwizard/evidence-research-skills --skill evidence-related-work
npx skills add verwizard/evidence-research-skills --skill evidence-survey-architect
```

Or copy any `skills/<skill-name>` folder directly into your host's skill directory (`~/.codex/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/`, `~/.cursor/skills/`, or `<workspace>/.agents/skills/`).

### Option B: Standard Input Cards

**1. Start an Upstream Evidence Review (`$evidence-lit-review`):**

```text
Start a targeted evidence review with $evidence-lit-review.

Topic: <research topic>
Core research questions (2–3): <specific questions, comparison axes, or failure modes>
Years & language: <start-year>–<end-year>; <English / Chinese / bilingual>
Target size & pilot: <e.g. 15–40 studies (zero API key) or 80–200 studies (--run-api); calibrate 3–5 sentinels first>
External extraction LLM (optional): <blank = host agent default | provider + model + optional base_url / reasoning_effort>
Mandatory sentinels (optional): <DOIs, CSTRs, or arXiv/OpenReview IDs for recall check>
Local materials (optional): <local PDF folder, .bib file, or read-only notes>
Bibliography style: <auto (GB/T 7714-2025 for Chinese, APA for English) | gbt7714-2025 | apa>
Output folder: <project_dir>
Downstream goal: Feed verified v3.0 bus into $evidence-exp-architect, $evidence-related-work, or $evidence-survey-architect
```

**2. Architect Falsifiable Experiments & Proposal (`$evidence-exp-architect`):**

```text
Use $evidence-exp-architect on my verified review folder <project_dir>.

Mode: <both | latex-paper | zh-thesis>
Domain intuition: <2–3 sentences on suspected failure mechanism>
Closed/paused routes: <prior negative trials not to repeat>
Compute & schedule envelope: <e.g. 1x RTX 4060 Ti 16GB, <=180 GPUh, 60 days>
Pause at Gate 1 (exp_gate1) after dual-window ClaimNov anti-scoop checks for my confirmation phrase.
```

**3. Compile Anti-Strawman Dual-Genre Related Work (`$evidence-related-work`):**

```text
Use $evidence-related-work on my verified review folder <project_dir>.

Mode: <both | latex-paper | zh-thesis>
Bridge exp_plan: <yes (auto-bridge locked Hxx) | no (standalone method brief)>
LaTeX options: <drop-in \cite{key} + --emit-standalone --compile-check>
Chinese thesis options: <GB/T 7714-2025 + optional export_docx_thesis.py --verify-xml>
Run pre-gate Unused-Chunk Anti-Strawman scan and pause at Gate (rw_outline) for my confirmation phrase.
```

**4. Compile High-Density Field Survey & Cross-Page Master Table (`$evidence-survey-architect`):**

```text
Use $evidence-survey-architect on my verified review folder <project_dir>.

Mode: <both | latex-survey | zh-survey>
Primary taxonomy & orthogonal axes: <e.g. 2-level method paradigm tree + evaluation/access orthogonal tags>
Unified mathematical notation: <harmonize conflicting metric/operator symbols into survey/notation.tex>
LaTeX & Word options: <cross-page longtable --compile-check + Chinese GB/T 7714-2025 --export-docx --verify-xml>
Pause at Gate (survey_architecture) after verifying 100% primary taxonomy coverage for my confirmation phrase.
```

### Option C: Optional Universal External LLM Connector (`plan_extract_batches.py --run-api`)

When extracting `>= 10` papers (or saving host context quota), users can freely plug in **any** external or local LLM without third-party SDKs or hardcoded model whitelists. Always preview token budgets with `--dry-run-cost` first; live runs enforce `batch_size=1` isolation, SQLite crash-resume (`_batches/api_cache.sqlite3`, zero duplicate billing), and inline 4-tier numeric grounding self-repair:

| Provider / Runtime | Wire Protocol | Example CLI Flags (`plan_extract_batches.py <project_dir> --run-api ...`) |
|---|---|---|
| **OpenAI** | OpenAI-compatible | `--provider openai --model <model_id> --reasoning-effort high --strict-enums` (`OPENAI_API_KEY`) |
| **DeepSeek / Qwen / SiliconFlow / OpenRouter** | OpenAI-compatible | `--provider openai --base-url <endpoint>/v1 --model <model_id> --api-key-env <ENV_NAME>` |
| **Google Gemini** | Gemini native | `--provider gemini --model <gemini_model_id> --strict-enums` (`GEMINI_API_KEY`) |
| **Anthropic Claude** | Anthropic native | `--provider anthropic --model <claude_model_id> --strict-enums` (`ANTHROPIC_API_KEY`) |
| **Local `Ollama` / `vLLM` / `SGLang`** | OpenAI-compatible | `--provider openai --base-url http://127.0.0.1:11434/v1 --model <local_model>` (auto `NO_PROXY`) |

---

## Repository Layout & Full 27-Script CLI Surface

- `VERSION.json`, `plugin.json`, `.claude-plugin/{plugin,marketplace}.json`: Single version SSOT and dual ecosystem plugin manifests.
- `AGENTS.md`, `CLAUDE.md`, `CITATION.cff`, `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`, `docs/BENCHMARK_V1.md`, `docs/adr/0001..0010-*.md`: Compact routing guide (`< 2 KB`), citation metadata, `Issue-First` governance, reproducible benchmark scorecard, and ADRs.
- `packages/evidence_core/`: 100% stdlib SSOT (`atomic_io.py`, `bibtex_utils.py`, `bus_schema.py`, `datapackage_v3.json`, `docx_ooxml.py`, `gate_lock.py`, `gbt7714.py`, `llm_batch_runner.py`, `numeric_grounding.py`, `scholarly_api.py`).
- `tools/`: `vendor_sync.py` (pure-text `_vendor` sync & SHA-256 check), `sync_manifests.py` (manifest generator & version parity check), `audit_gate.py` (4-stage blank-context cross-skill auditor), and `run_benchmark.py` (deterministic 4-stage + 12-mutation + 100-paper crash-resume benchmark).
- `skills/evidence-lit-review/` (11 CLI scripts):
  - `skills/evidence-lit-review/scripts/init_review_project.py`
  - `skills/evidence-lit-review/scripts/review_status.py`
  - `skills/evidence-lit-review/scripts/lit_search.py`
  - `skills/evidence-lit-review/scripts/fetch_open_fulltext.py`
  - `skills/evidence-lit-review/scripts/plan_extract_batches.py`
  - `skills/evidence-lit-review/scripts/upsert_records.py`
  - `skills/evidence-lit-review/scripts/sync_derived.py`
  - `skills/evidence-lit-review/scripts/verify_numeric_grounding.py`
  - `skills/evidence-lit-review/scripts/verify_citations.py`
  - `skills/evidence-lit-review/scripts/review_lint.py`
  - `skills/evidence-lit-review/scripts/migrate_v2_to_v3.py`
- `skills/evidence-exp-architect/` (5 CLI scripts):
  - `skills/evidence-exp-architect/scripts/init_exp_plan.py`
  - `skills/evidence-exp-architect/scripts/novelty_probe.py`
  - `skills/evidence-exp-architect/scripts/gate.py`
  - `skills/evidence-exp-architect/scripts/bind_exp_logs.py`
  - `skills/evidence-exp-architect/scripts/exp_plan_lint.py`
- `skills/evidence-related-work/` (5 CLI scripts):
  - `skills/evidence-related-work/scripts/init_related_work.py`
  - `skills/evidence-related-work/scripts/gate.py`
  - `skills/evidence-related-work/scripts/compile_bib_subset.py`
  - `skills/evidence-related-work/scripts/export_docx_thesis.py`
  - `skills/evidence-related-work/scripts/related_work_lint.py`
- `skills/evidence-survey-architect/` (6 CLI scripts):
  - `skills/evidence-survey-architect/scripts/init_survey.py`
  - `skills/evidence-survey-architect/scripts/check_taxonomy_coverage.py`
  - `skills/evidence-survey-architect/scripts/check_notation_drift.py`
  - `skills/evidence-survey-architect/scripts/gate.py`
  - `skills/evidence-survey-architect/scripts/compile_master_table.py`
  - `skills/evidence-survey-architect/scripts/survey_lint.py`
- `examples/showcase/toy_arxiv_rag_dg/`: `< 150 KB` self-contained public arXiv showcase covering all four skills (`lit` + `exp` + `rw` + `survey`).
- `evals/` & `tests/`: Per-skill bilingual trigger/execution benchmarks (`evals/<skill>/evals.json`) and Tier-0 contract, functional, and mutation test suites (`tests/_meta/`, `tests/test_lit_review_scripts.py`, `tests/test_exp_architect.py`, `tests/test_related_work.py`, `tests/test_llm_batch_runner.py`, `tests/test_survey_architect.py`).
