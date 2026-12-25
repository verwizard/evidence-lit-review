# Evidence Lit Review (`v3.3.1`)

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/verwizard/evidence-lit-review/actions/workflows/test.yml"><img src="https://github.com/verwizard/evidence-lit-review/actions/workflows/test.yml/badge.svg" alt="Tests CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.8%E2%80%933.12%20(stdlib--only)-brightgreen.svg" alt="Python 3.8-3.12 stdlib-only">
  <img src="https://img.shields.io/badge/Agent%20Skills-v3.3.1-purple.svg" alt="Agent Skills v3.3.1">
</p>

**`evidence-lit-review`** (formerly `lit-review-v2`) is an open-standard Agent Skill for **evidence-traceable, anti-hallucination literature reviews** optimized for STEM, AI, and empirical research. It works natively across **Codex**, **Antigravity**, **Claude Code**, and **Cursor**.

Every claim traces back to a specific study and concrete section/table/page locator; quantitative findings are cross-checked deterministically against lossless full-text caches; paywalled abstracts are strictly separated from full-text evidence (`partial` vs `strong`) with a legal BYOP missing-fulltext checklist; methodological quality is scored independently from access depth; publisher DOIs, Chinese CNKI/CSTR identifiers, and retractions are verified against live scholarly APIs; Chinese reviews render natively to **GB/T 7714—2025** (with `2015` fallback); and AI assistance is disclosed in alignment with **Cochrane RAISE 2026** and emerging **PRISMA-AI** guidance.

All **11 deterministic CLI tools** use **100% Python standard library** (zero mandatory third-party packages, `Python 3.8–3.12`, `python -I` isolated-mode safe, Windows / macOS / Linux with encoding-aware atomic writes; `fetch_open_fulltext.py` optionally detects local `pymupdf`/`pypdf`/`pdfplumber` when parsing standalone PDFs).

---

## End-to-End Architecture

```mermaid
flowchart LR
    A["init_review_project.py<br/>v3.0 10-Table Scaffold + Disclosure"] --> B["lit_search.py<br/>OpenAlex / Crossref / arXiv / S2<br/>+ Snowball + --upgrade-preprints"]
    B --> C["screening.csv<br/>Single Source of Bibliographic Truth"]
    C --> D["fetch_open_fulltext.py<br/>Dual-Tier .full.md + Adaptive .md<br/>+ --show-section Drill-Down"]
    D --> E["plan_extract_batches.py & upsert_records.py<br/>Map-Reduce (>=10) + Drift Audit + Safe CSV"]
    E --> F["evidence_table.csv (21 cols)<br/>+ Route / Comparison / Conflict / Claims"]
    F --> G["verify_numeric_grounding.py & verify_citations.py<br/>4-Tier Numeric Check + Publisher DOI Gate"]
    G --> H["sync_derived.py & review_lint.py --strict<br/>BibTeX / CSL-JSON / Rendered Refs / 0E-0W Gate"]
```

---

## Verified Benchmark Progression (`v2.1` → `v3.1`)

Measured via zero-hint, memoryless blind subagent evaluations (STEM/AI mixed open-access + paywalled venues, plus cross-session incremental update from `2024–2025` to `2024–2026`):

| Metric | `v2.1` Cold-Start (8 kept) | `v3.0-rc` Cold-Start (10 kept) | `v3.1` Mixed-Venue Blind (10 kept) | `v3.1` Cross-Session Update (+4 → 14 kept) |
| :--- | :---: | :---: | :---: | :---: |
| Total tool calls | 94 | 79 | **60** (`-36.2%` vs `v2.1`) | 74 (fresh session) |
| Web searches (`search_web`) | 43 | 16 | **3** (**`-93.0%`** vs `v2.1`) | **2** |
| Ad-hoc Python helper scripts written | Multiple | Multiple | **0** | **0** |
| Shell command failures | Multiple | Few | **0** | **0** |
| Live citation verification | Not built-in | 16/16 | **10/10** (5/5 publisher DOIs via Crossref) | **14/14** (7/7 publisher DOIs via Crossref) |
| Incremental `[1]`–`[10]` ref freeze | — | — | Baseline snapshot | **10/10 = 100% frozen** (`[11]`–`[14]` appended) |
| `review_lint.py --strict` | — | `0 errors / 0 warnings` | **`0 errors / 0 warnings`** | **`0 errors / 0 warnings`** |

---

## Quick Start (2 Steps)

### 1. Install the Skill

Clone or unpack this repository into a directory named `evidence-lit-review` under your agent host's skills folder, then restart or refresh your session.

| Agent Host | User-Level Path (Windows / macOS & Linux) | Project-Level Path | Invocation |
| :--- | :--- | :--- | :--- |
| **Codex** | `%USERPROFILE%\.codex\skills\evidence-lit-review\` / `~/.codex/skills/evidence-lit-review/` | `<workspace>/.agents/skills/evidence-lit-review/` | `$evidence-lit-review` |
| **Antigravity** | `~/.gemini/config/skills/evidence-lit-review/` | `<workspace>/.agents/skills/evidence-lit-review/` | Auto-routed or mention `evidence-lit-review` |
| **Claude Code** | `%USERPROFILE%\.claude\skills\evidence-lit-review\` / `~/.claude/skills/evidence-lit-review/` | `<workspace>/.claude/skills/evidence-lit-review/` | `/evidence-lit-review` or auto-routed |
| **Cursor** | `%USERPROFILE%\.cursor\skills\evidence-lit-review\` / `~/.cursor/skills/evidence-lit-review/` | `<workspace>/.cursor/skills/evidence-lit-review/` | Auto-routed or mention `evidence-lit-review` |

**Install & update via Git (Codex example; adjust target path for other hosts):**

```powershell
# Windows (PowerShell)
git clone git@github.com:verwizard/evidence-lit-review.git "$env:USERPROFILE\.codex\skills\evidence-lit-review"
git -C "$env:USERPROFILE\.codex\skills\evidence-lit-review" pull
```

```bash
# macOS / Linux (bash / zsh)
git clone git@github.com:verwizard/evidence-lit-review.git "$HOME/.codex/skills/evidence-lit-review"
git -C "$HOME/.codex/skills/evidence-lit-review" pull
```

### 2. Prompt Your Review

Invoke `$evidence-lit-review` in Codex (or describe your review task in any compatible host; short Related Work requests under 5 papers automatically stay lightweight inline without empty CSV scaffolds):

```text
Start a targeted evidence review with $evidence-lit-review.

Topic: <research topic>
Core research questions (2–3): <specific questions, comparison axes, or failure modes>
Years & language: <start-year>–<end-year>; <English / Chinese / bilingual>
Target size & pilot: <e.g. 15–25 studies; calibrate rubric on 3–5 sentinels first>
Mandatory sentinels (optional): <DOIs, CSTRs, or arXiv/OpenReview IDs for recall check>
Local materials (optional): <local PDF folder, .bib file, or read-only notes>
Inclusion / Exclusion criteria: <optional>
Bibliography style: <auto (GB/T 7714-2025 for Chinese, APA for English) | gbt7714-2025 | apa>
Output folder: <optional; defaults to a topic-named directory in the workspace>
Downstream goal (optional): <e.g. Related Work draft, thesis proposal, or experiment design>
```

---

## Key Deliverables

Every review produces a self-contained project folder with 10 normalized `v3.0` CSV tables and audit reports:

1. **`review_draft.md`**: Full evidence-grounded synthesis draft, Cochrane RAISE 2026 / PRISMA-AI Section `2.1` disclosure, and deterministically rendered numbered bibliography (supporting `GB/T 7714—2025`, `GB/T 7714—2015`, and `APA`).
2. **`screening.csv`**: Single source of bibliographic truth (`doi`, `arxiv_id`, `openreview_id`, `source_url`, plus zero-column CSTR support) with Pass A / Pass B screening decisions and reasons.
3. **`evidence_table.csv`**: Slim 21-column analytical extraction table (zero duplicate bibliographic columns) with concrete `evidence_locator` anchors and decoupled `evidence_strength` vs `methodological_quality`.
4. **`numeric_grounding_report.json` & `citation_verification_report.json`**: Deterministic 4-tier numeric grounding against `_fulltext_cache/*.full.md` plus bilingual live citation verification across Crossref, OpenAlex, `doi.org` (CNKI fallback), CSTR, arXiv, and OpenReview.
5. **`review_lint_report.json` & `datapackage.json`**: Structural, controlled-vocabulary, cross-table, anti-boilerplate, GRADE sanity, narrow-citation, and `--strict` / `--blind-audit` disclosure gate reports alongside the self-contained Frictionless Data Package contract.
6. **Supporting matrices & exports**: `search_log.csv`, `claim_registry.csv`, `comparison_matrix.csv`, `conflict_matrix.csv`, `evidence_matrix_by_route.csv`, `reference_map.csv`, `coverage_audit.csv`, `bibliometrics.csv`, `missing_fulltext_manifest.csv` (when paywalled full text is absent), `references.bib`, `references.csl.json`, and `metadata.json`.

---

## Repository Layout

- `SKILL.md`: Open-standard skill manifest and core workflow instructions.
- `agents/openai.yaml`: Codex UI metadata (`Evidence Lit Review`) and default prompt.
- `scripts/init_review_project.py`: Scaffolds a `v3.0` review directory (`--lang auto|zh|en`, `--search-mode`, `--ai-model`).
- `scripts/lit_search.py`: Multi-source academic search (`OpenAlex` / `Crossref` / `arXiv` / `Semantic Scholar`), backward & forward citation snowballing (`--snowball-from`), 4-tier deduplication, retracted auto-exclusion, batch preprint upgrading (`--upgrade-preprints` with `--only-kept` / `--records` / `--dry-run`), and live bibliometrics enrichment (`--enrich-bibliometrics`).
- `scripts/fetch_open_fulltext.py`: Dual-tier stdlib-first open full-text & Markdown table extractor writing 100% lossless `<id>.full.md` archives + role-adaptive `<id>.md` cards (`12k` high-value / `4k` standard / `1.8k` low-value budgets) with `--show-section "<regex>"` lossless drill-down and DOI abstract fallback.
- `scripts/plan_extract_batches.py`: Cross-host Map-Reduce batch planner (`--plan`), merger (`--merge`), and 5-axis cross-batch drift auditor (`--audit-only`) for `>= 10`-paper reviews, emitting a backend-agnostic `_batches/batch_plan.json` task contract.
- `scripts/upsert_records.py`: Schema-validated JSON/JSONL/stdin partial-patch upsert CLI for all 10 CSV tables with UTF-8-BOM output.
- `scripts/sync_derived.py`: Deterministically builds `reference_map.csv`, `coverage_audit.csv`, `bibliometrics.csv` baseline rows + CCF tiers, `references.bib`, `references.csl.json`, `metadata.json` counts, rendered references, and `--import-bib` seed import.
- `scripts/verify_numeric_grounding.py`: Deterministic 4-tier numeric grounding verifier (`exact`, `scaled_percent`, `rounded`, local-block `derived_delta_or_ratio`) cross-checking `evidence_table.csv`, `claim_registry.csv`, and `review_draft.md` against `_fulltext_cache/*.full.md`.
- `scripts/verify_citations.py`: Bilingual publisher-DOI-first citation verifier across Crossref, OpenAlex, `doi.org` (CNKI fallback), CSTR, arXiv, and OpenReview.
- `scripts/review_lint.py`: Comprehensive structural, semantic, anti-boilerplate, numeric-grounding cross-gate, and `--strict` / `--blind-audit` Cochrane RAISE 2026 / PRISMA-AI linter.
- `scripts/review_status.py`: 30-second cold-start project status summary (`<project_dir>`) and zero-cost environment preflight (`--doctor`).
- `scripts/migrate_v2_to_v3.py`: One-command lossless migrator from legacy `lit-review-v2` (`v2.0`–`v2.2`) projects to `v3.0`.
- `scripts/atomic_io.py`, `scripts/datapackage_v3.json`, `scripts/schema.py`: Windows-safe atomic CSV/JSON I/O (`utf-8-sig` BOM + `WinError` lock retry + `GB18030` fallback), self-contained Frictionless bus contract, and 10-table schemas.
- `references/`: `workflow.md`, `schemas.md`, `mini-example.md`, `scripts-cli.md`, `mcp-integration.md`, and `map-reduce-protocol.md`.
- `evals/evals.json`: 30 bilingual trigger-routing evaluations + 4 end-to-end execution contracts.
- `tests/`: Automated offline script tests (`test_scripts.py`) and package specification self-tests (`test_skill_spec.py`).

---

## Manual CLI Workflow (Optional)

```powershell
$SkillDir = "$env:USERPROFILE\.codex\skills\evidence-lit-review"

# 1. Initialize a v3 review project
python "$SkillDir\scripts\init_review_project.py" --output "D:\my-review" --topic "your topic" --start-year 2024 --end-year 2026 --ai-model "codex-agent"

# 2. Search, snowball, and upgrade published arXiv preprints
python "$SkillDir\scripts\lit_search.py" "D:\my-review" --query "your search keywords" --sources openalex,arxiv
python "$SkillDir\scripts\lit_search.py" "D:\my-review" --snowball-from "R01,R02" --direction both
python "$SkillDir\scripts\lit_search.py" "D:\my-review" --upgrade-preprints --mailto "you@example.edu"

# 3. Extract dual-tier open full text (.full.md + adaptive .md), plan batches (>=10 papers), and merge/upsert
python "$SkillDir\scripts\fetch_open_fulltext.py" "D:\my-review" --update-screening-status --mailto "you@example.edu"
python "$SkillDir\scripts\plan_extract_batches.py" "D:\my-review" --plan --batch-size 4 --routes "route-a,route-b"
python "$SkillDir\scripts\plan_extract_batches.py" "D:\my-review" --merge --strict-enums

# 4. Verify numeric grounding, enrich bibliometrics, sync derived artifacts, verify citations, and run blind-audit strict lint
python "$SkillDir\scripts\review_status.py" --doctor
python "$SkillDir\scripts\verify_numeric_grounding.py" "D:\my-review"
python "$SkillDir\scripts\lit_search.py" "D:\my-review" --enrich-bibliometrics --mailto "you@example.edu"
python "$SkillDir\scripts\sync_derived.py" "D:\my-review" --assign-missing-refs --bib-style auto
python "$SkillDir\scripts\verify_citations.py" "D:\my-review" --mailto "you@example.edu"
python "$SkillDir\scripts\review_lint.py" "D:\my-review" --blind-audit --strict
```

Run the full cross-platform test suite locally:

```bash
python -m unittest discover -s tests -v
```

---

## Evidence & Transparency Boundaries

- Curated API/seed reviews are labeled **targeted evidence reviews**—never claim PRISMA systematic-review coverage without a user-supplied reproducible protocol and full database exports.
- Never fabricate authors, DOIs, metrics, or locators. Mark paywalled or abstract-only items as `partial` and separate `verified:` from `not_verified:`.
- Never rank studies across mismatched datasets, splits (`split_or_design`), regimes (`protocol_or_regime`), extra data, or model scales.
- Track AI assistance transparently in `metadata.json` (`ai_assistance_disclosure`) and Section `2.1` of `review_draft.md`, keeping `human_verification_status: "pending"` until a human researcher completes verification.
