# Evidence Research Skills (`v4.0.0`)

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml"><img src="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml/badge.svg" alt="Tests CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.8%E2%80%933.12%20(stdlib--only)-brightgreen.svg" alt="Python 3.8-3.12 stdlib-only">
  <img src="https://img.shields.io/badge/Agent%20Skills%20%26%20Plugins-v4.0.0-purple.svg" alt="Agent Skills v4.0.0">
</p>

**`evidence-research-skills`** (evolved from `evidence-lit-review`) is an open-standard, **100% Python standard-library** Agent Skill suite for **anti-hallucination literature synthesis and falsifiable research experiment design**. It runs natively across **Codex**, **Antigravity**, **Claude Code**, and **Cursor / Grok Build**, supporting both single-skill standalone installation and full plugin installation.

## Positioning & Academic Integrity Boundaries

- **Deterministic truth ledgers over prompt ceremony**: Every quantitative claim is grounded deterministically against lossless full-text caches (`_fulltext_cache/*.full.md`), citations and retractions are verified against live scholarly APIs (`Crossref`, `OpenAlex`, `doi.org`, `CSTR`, `arXiv`, `OpenReview`), and downstream experiment plans are cryptographically locked to the upstream 10-table `v3.0` CSV evidence bus via zero-TOCTOU `SHA-256` gates.
- **Human research sovereignty**: AI assistance is disclosed transparently in alignment with **Cochrane RAISE 2026** and emerging **PRISMA-AI** guidance (`human_verification_status: "pending"` until human review). Hypothesis selection enforces a cross-turn `>= 15s` cooldown + researcher-chosen confirmation phrase and real hardware bounds (or `--strict-tty`).
- **Known boundaries**: Core scripts use zero mandatory third-party packages (`Python 3.8–3.12`, `python -I` isolated-mode safe); standalone PDF extraction optionally uses locally installed `pymupdf`/`pypdf`/`pdfplumber` and otherwise degrades cleanly to arXiv HTML, DOI official abstracts, and `missing_fulltext_manifest.csv` for legal institutional retrieval.

---

## Suite Skills (`v4.0.0`)

```mermaid
flowchart LR
    subgraph Up["1. skills/evidence-lit-review (Upstream Evidence Compiler)"]
        L1["init_review_project.py / lit_search.py<br/>Multi-source + Snowball + Co-citation + Sentinels"] --> L2["fetch_open_fulltext.py / plan_extract_batches.py<br/>Lossless .full.md + Adaptive .md + Map-Reduce"]
        L2 --> L3["10-Table v3.0 CSV Bus + datapackage.json<br/>GB/T 7714-2025 / APA / BibTeX / CSL-JSON"]
        L3 --> L4["verify_numeric_grounding.py + verify_citations.py<br/>+ review_lint.py --blind-audit --strict"]
    end

    subgraph DownC["2. skills/evidence-exp-architect (Falsifiable Experiment & Proposal Architect)"]
        C1["init_exp_plan.py + human_prior.md<br/>Pre-AI Intuition & Compute Envelope"] --> C2["candidates.json + novelty_probe.py<br/>ClaimNov 0-6m + 6-24m Anti-Scoop Audit"]
        C2 --> C3["gate.py (exp_gate1.approval.json)<br/>>=15s Cooldown + Phrase + 10-CSV SHA-256 Lock"]
        C3 --> C4["mve_preregistration.md + ablation_matrix.csv<br/>bind_exp_logs.py + exp_plan_lint.py --strict"]
    end

    L4 ==>|"Read-only SHA-256 Bus"| C1
```

| Skill | Path | Purpose | Do Not Use For |
| :--- | :--- | :--- | :--- |
| **`evidence-lit-review`** | `skills/evidence-lit-review` | Multi-source search, snowballing, co-citation, two-stage screening, dual-tier full-text extraction, 10-table `v3.0` CSV evidence bus, CNKI/CSTR/Crossref verification, 4-tier numeric grounding, `GB/T 7714—2025` / BibTeX export | Single-paper notes, brief Q&A, statistical meta-analysis pooling, or unprotocolled PRISMA claims |
| **`evidence-exp-architect`** | `skills/evidence-exp-architect` | Consumes a verified `v3.x` review bus read-only to build formula/code-anchored orthogonal hypotheses, `ClaimNov` dual-window (`0–6m` + `6–24m`) anti-scoop audits, SHA-256 HITL gate locks, 48h MVE preregistrations, log-bound ablation tables, and English/Chinese proposals | Ad-hoc brainstorming without an upstream evidence bus, literature search from scratch, or prose `Related Work` copy-editing |

---

## 30-Second Offline Dry-Run (Zero API Keys, Zero Dependencies)

Clone the repository and audit the bundled public arXiv showcase (`examples/showcase/toy_arxiv_rag_dg`, covering both upstream `evidence-lit-review` and downstream `evidence-exp-architect` artifacts):

```bash
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Installation (Standalone Single Skill or Full Plugin)

Every skill in `skills/<skill-name>/` carries a vendored pure-text copy of `evidence_core` (`scripts/_vendor/evidence_core/`), so you can install **one skill by itself** or install the **entire repository** as a plugin (`plugin.json` + `.claude-plugin/`).

### Option A: Install Individual Skills (`gh skill` / `npx skills` / Manual Copy)

```bash
# Install a single skill via npx skills or gh skill
npx skills add verwizard/evidence-research-skills --skill evidence-lit-review
npx skills add verwizard/evidence-research-skills --skill evidence-exp-architect
```

Or copy `skills/evidence-lit-review` and/or `skills/evidence-exp-architect` directly into your host's skill directory (`~/.codex/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/`, `~/.cursor/skills/`, or `<workspace>/.agents/skills/`).

### Option B: Standard Input Cards

**1. Start an Upstream Evidence Review (`$evidence-lit-review`):**

```text
Start a targeted evidence review with $evidence-lit-review.

Topic: <research topic>
Core research questions (2–3): <specific questions, comparison axes, or failure modes>
Years & language: <start-year>–<end-year>; <English / Chinese / bilingual>
Target size & pilot: <e.g. 15–25 studies; calibrate rubric on 3–5 sentinels first>
Mandatory sentinels (optional): <DOIs, CSTRs, or arXiv/OpenReview IDs for recall check>
Local materials (optional): <local PDF folder, .bib file, or read-only notes>
Bibliography style: <auto (GB/T 7714-2025 for Chinese, APA for English) | gbt7714-2025 | apa>
Output folder: <project_dir>
Downstream goal: Feed verified v3.0 bus into $evidence-exp-architect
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

---

## Repository Layout & CLI Surface

- `VERSION.json`, `plugin.json`, `.claude-plugin/{plugin,marketplace}.json`: Single version SSOT and dual ecosystem plugin manifests.
- `AGENTS.md`, `CLAUDE.md`, `CITATION.cff`, `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`, `docs/adr/0001..0010-*.md`: Compact routing guide (`< 2 KB`), citation metadata, `Issue-First` governance, and architectural decision records.
- `packages/evidence_core/`: 100% stdlib SSOT (`atomic_io.py`, `bus_schema.py`, `datapackage_v3.json`, `gate_lock.py`, `gbt7714.py`, `scholarly_api.py`).
- `tools/`: `vendor_sync.py` (pure-text `_vendor` sync & SHA-256 check), `sync_manifests.py` (manifest generator & version parity check), and `audit_gate.py` (blank-context cross-skill auditor).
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
- `examples/showcase/toy_arxiv_rag_dg/`: `< 150 KB` self-contained public arXiv showcase covering both skills.
- `evals/` & `tests/`: Per-skill bilingual trigger/execution benchmarks (`evals/<skill>/evals.json`) and Tier-0 contract, functional, and mutation test suites (`tests/_meta/`, `tests/test_lit_review_scripts.py`, `tests/test_exp_architect.py`).
