# Dual-Genre Compilation, GB/T 7714-2025 Word Export & CLI Reference

## Table of Contents

- [Dual-Genre Deliverable Contracts](#dual-genre-deliverable-contracts)
- [1. Related Work Initializer (`init_related_work.py`)](#1-related-work-initializer-init_related_workpy)
- [2. Cryptographic Outline Gate (`gate.py`)](#2-cryptographic-outline-gate-gatepy)
- [3. Zero-Orphan BibTeX Subset Compiler (`compile_bib_subset.py`)](#3-zero-orphan-bibtex-subset-compiler-compile_bib_subsetpy)
- [4. Chinese Thesis OOXML Exporter (`export_docx_thesis.py`)](#4-chinese-thesis-ooxml-exporter-export_docx_thesispy)
- [5. Five-Layer Related Work Linter (`related_work_lint.py`)](#5-five-layer-related-work-linter-related_work_lintpy)

---

## Dual-Genre Deliverable Contracts

- **`--mode latex-paper`**:
  - Produces a clean drop-in fragment `related_work/related_work.tex` (`\section{Related Work}` + thematic `\subsection{...}` blocks ready for `\input{related_work.tex}`) using canonical BibTeX keys (`\cite{key}`, or `\citet`/`\citep` with `--natbib`), paired with zero-orphan `related_work/related_work.bib`.
  - Optionally emits `related_work/related_work_standalone.tex` (`--emit-standalone`) and executes isolated sandbox `pdflatex -> bibtex -> pdflatex -> pdflatex` validation (`--compile-check`) blocking `??` undefined citations, BibTeX errors, and `Overfull \hbox (> 10pt)`.
- **`--mode zh-thesis`**:
  - Produces `related_work/related_work_zh.md` organized as Chinese opening/thesis《国内外研究现状》with thematic `###` sections, comparative summary table, inline `[N]` citations, Cochrane RAISE 2026 / PRISMA-AI disclosure, and deterministic **`GB/T 7714—2025`** bibliography (`[J/OL]`, `[C/OL]`, `[PP/OL]`, `[D/OL]`, `[DS/OL]`, surname initial-cap for Western authors, mandatory `[YYYY-MM-DD]` access dates for online items; `--gbt-profile 2015` fallback supported).
  - Optionally compiles `related_work/related_work_zh.docx` via `export_docx_thesis.py` (Pandoc OMML equations + 100% stdlib OOXML post-processing: `Times New Roman` + `宋体` dual fonts, `w:firstLineChars="200"` two-character first-line indentation, and `1.5pt`/`0.75pt` three-line tables with `w:tblHeader`).
- **`--mode both`**: Produces and verifies both English LaTeX and Chinese thesis deliverables against the same locked CARS outline and upstream evidence bus.

---

## 1. Related Work Initializer (`init_related_work.py`)

Verifies upstream `v3.x` 10-table bus compatibility read-only, optionally bridges a locked `exp_plan/` positioning state into `related_work/our_method_brief.md`, and scaffolds `related_work/`.

- Flags: `--mode`, `--no-bridge-exp-plan`, `--ai-model`, `--force`

```bash
python scripts/init_related_work.py <project_dir> --mode both --ai-model "model-id"
```

---

## 2. Cryptographic Outline Gate (`gate.py`)

Runs pre-gate Unused-Chunk Anti-Strawman scanning across `_fulltext_cache/*.full.md`, renders `related_work/gate_outline_review.md`, enforces `>= 15s` cross-turn cooldown plus researcher `--confirm-phrase` and decision note (or `--strict-tty`), and writes SHA-256 lock `related_work/gates/rw_outline.approval.json`.

- Flags: `--action`, `--gate`, `--choice`, `--confirm-phrase`, `--gpus`, `--max-days`, `--human-note`, `--reviewer`, `--strict-tty`, `--cooldown-sec`

```bash
python scripts/gate.py <project_dir> --action prepare --gate rw_outline
# Pause for researcher review in a separate turn, then approve:
python scripts/gate.py <project_dir> --action approve --gate rw_outline --choice APPROVE_OUTLINE --confirm-phrase "phrase" --human-note "Approved 4 CARS axes and bounded anti-strawman notes"
python scripts/gate.py <project_dir> --action verify --gate rw_outline
```

---

## 3. Zero-Orphan BibTeX Subset Compiler (`compile_bib_subset.py`)

Parses all LaTeX citation commands in `related_work.tex`, blocks retracted/failed citations and unresolved keys (`CiteAnchor` abstention), emits a zero-orphan `related_work.bib` subset, and optionally generates a standalone wrapper and runs sandboxed `pdflatex`/`bibtex` compilation checks.

- Flags: `--tex-file`, `--output-bib`, `--natbib`, `--emit-standalone`, `--compile-check`, `--report`

```bash
python scripts/compile_bib_subset.py <project_dir> --emit-standalone --compile-check
```

---

## 4. Chinese Thesis OOXML Exporter (`export_docx_thesis.py`)

Converts `related_work_zh.md` via optional Layer-1 Pandoc (preserving native Word OMML math) and applies 100% stdlib OOXML post-processing for dual fonts (`Times New Roman` + `宋体`), `2`-character first-line indentation, and standard `1.5pt`/`0.75pt` three-line tables with repeating headers, plus `--verify-xml` structural auditing.

- Flags: `--input-md`, `--output-docx`, `--reference-doc`, `--postprocess-only`, `--verify-xml`, `--require-pandoc`, `--report`

```bash
python scripts/export_docx_thesis.py <project_dir> --verify-xml
```

---

## 5. Five-Layer Related Work Linter (`related_work_lint.py`)

Runs zero-TOCTOU SHA-256 verification across upstream and `related_work/` artifacts, checking (1) citation closure & zero retractions, (2) Unused-Chunk Anti-Strawman contradictions, (3) `CiteAnchor` abstentions & residue, (4) anti-laundry-list syntax, Move-3 closure & landmark coverage, and (5) 4-tier quantitative numeric grounding across `.tex` and `.md`.

- Flags: `--mode`, `--gbt-profile`, `--scan-unused-only`, `--strict`, `--blind-audit`, `--output`

```bash
python scripts/related_work_lint.py <project_dir> --scan-unused-only
python scripts/related_work_lint.py <project_dir> --mode both --strict
python scripts/related_work_lint.py <project_dir> --mode both --blind-audit --strict
```
