# Master Cross-Page `longtable` Compiler, Dual-Genre Contracts & CLI Reference

## Table of Contents

- [Dual-Genre Survey Deliverable Contracts](#dual-genre-survey-deliverable-contracts)
- [1. Survey Initializer (`init_survey.py`)](#1-survey-initializer-init_surveypy)
- [2. Multi-Axis Taxonomy Coverage Verifier (`check_taxonomy_coverage.py`)](#2-multi-axis-taxonomy-coverage-verifier-check_taxonomy_coveragepy)
- [3. Notation Ledger & Drift Verifier (`check_notation_drift.py`)](#3-notation-ledger--drift-verifier-check_notation_driftpy)
- [4. Cryptographic Architecture Gate (`gate.py`)](#4-cryptographic-architecture-gate-gatepy)
- [5. Cross-Page Master Table Compiler (`compile_master_table.py`)](#5-cross-page-master-table-compiler-compile_master_tablepy)
- [6. Five-Layer Survey Linter (`survey_lint.py`)](#6-five-layer-survey-linter-survey_lintpy)

---

## Dual-Genre Survey Deliverable Contracts

- **`--mode latex-survey`**:
  - Emits `survey/notation.tex`, cross-page `survey/master_comparison_table.tex` (`\begin{longtable}` with `p{...}` wrapped columns, `\endfirsthead`/`\endhead`/`\endfoot`/`\endlastfoot`, escaped specials, and verified `\cite{key}`), `survey/survey.tex` (importing both files and citing 100% of `keep` studies), and zero-orphan `survey/survey.bib`.
- **`--mode zh-survey`**:
  - Emits `survey/master_comparison_table_zh.md`, `survey/survey_zh.md` (citing 100% of `[1]..[N]` studies with unified notation, comparative summary table, open challenges, Cochrane RAISE 2026 / PRISMA-AI disclosure, and **`GB/T 7714—2025`** references), plus optional `survey/survey_zh.docx` (`Times New Roman` + `宋体`, `2`-char indent, `1.5pt`/`0.75pt` three-line tables with `w:tblHeader`, and OMML equations).
- **`--mode both`**: Compiles and audits both English LaTeX and Chinese deliverables against the same SHA-256-locked `survey_architecture` gate.

---

## 1. Survey Initializer (`init_survey.py`)

Verifies upstream `v3.x` 10-table bus compatibility read-only, seeds initial primary taxonomy leaves and `paper_taxonomy_map.csv` from `evidence_matrix_by_route.csv` / `evidence_table.csv`, and scaffolds `survey/`.

- Flags: `--mode`, `--ai-model`, `--force`

```bash
python scripts/init_survey.py <project_dir> --mode both --ai-model "model-id"
```

---

## 2. Multi-Axis Taxonomy Coverage Verifier (`check_taxonomy_coverage.py`)

Validates `survey/taxonomy_dag.json` and `survey/paper_taxonomy_map.csv` for acyclic rooted structure, orthogonal tag vocabularies, node densities $\rho(n)$, leaf balance, and 100% mutually-exclusive primary coverage of all `keep` studies.

- Flags: `--dag`, `--map`, `--min-leaf-size`, `--max-leaf-share`, `--strict`, `--output`

```bash
python scripts/check_taxonomy_coverage.py <project_dir> --min-leaf-size 1 --max-leaf-share 0.60 --strict
```

---

## 3. Notation Ledger & Drift Verifier (`check_notation_drift.py`)

Validates `survey/notation_registry.json`, deterministically compiles `survey/notation.tex` (`--emit-tex`), and scans `survey/survey.tex` + `survey/survey_zh.md` (`--scan-drafts`) for missing header inclusion, inline macro redefinitions, forbidden raw symbols, and use-before-definition drift.

- Flags: `--registry`, `--emit-tex`, `--scan-drafts`, `--strict`, `--output`

```bash
python scripts/check_notation_drift.py <project_dir> --emit-tex
python scripts/check_notation_drift.py <project_dir> --scan-drafts --strict
```

---

## 4. Cryptographic Architecture Gate (`gate.py`)

Runs taxonomy coverage validation and deterministic `notation.tex` compilation, renders `survey/gate_architecture_review.md`, enforces `>= 15s` cross-turn cooldown plus researcher `--confirm-phrase` and rationale note (or `--strict-tty`), and writes SHA-256 lock `survey/gates/survey_architecture.approval.json`.

- Flags: `--action`, `--gate`, `--choice`, `--confirm-phrase`, `--gpus`, `--max-days`, `--human-note`, `--reviewer`, `--strict-tty`, `--cooldown-sec`

```bash
python scripts/gate.py <project_dir> --action prepare --gate survey_architecture
python scripts/gate.py <project_dir> --action approve --gate survey_architecture --choice APPROVE_ARCHITECTURE --confirm-phrase "phrase" --human-note "Approved 5-leaf taxonomy DAG, unified notation.tex, and master table columns"
python scripts/gate.py <project_dir> --action verify --gate survey_architecture
```

---

## 5. Cross-Page Master Table Compiler (`compile_master_table.py`)

Joins verified upstream CSVs with `survey/paper_taxonomy_map.csv` to deterministically emit cross-page LaTeX `longtable` (`survey/master_comparison_table.tex`), `survey/master_comparison_table_zh.md`, and zero-orphan `survey/survey.bib`, with optional 3-pass sandbox `pdflatex`/`xelatex` + `bibtex` atomic compilation checks (`--compile-check`, blocking `??` and `Overfull \hbox > 10pt`).

- Flags: `--spec`, `--output-tex`, `--output-md`, `--output-bib`, `--natbib`, `--emit-standalone`, `--compile-check`, `--report`

```bash
python scripts/compile_master_table.py <project_dir> --emit-standalone --compile-check
```

---

## 6. Five-Layer Survey Linter (`survey_lint.py`)

Runs zero-TOCTOU SHA-256 gate verification, 100% `keep`-study taxonomy/table/prose/BibTeX closure, notation zero-drift scanning, anti-laundry-list & disclosure auditing, 4-tier quantitative numeric grounding across `.tex` and `.md`, and optional Chinese `.docx` OOXML export/verification.

- Flags: `--mode`, `--gbt-profile`, `--export-docx`, `--require-pandoc`, `--verify-xml`, `--strict`, `--blind-audit`, `--output`

```bash
python scripts/survey_lint.py <project_dir> --mode both --export-docx --verify-xml --strict
python scripts/survey_lint.py <project_dir> --mode both --blind-audit --strict
```
