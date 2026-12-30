---
name: evidence-related-work
description: "Compiles CARS-structured Related Work and thesis literature status (论文相关工作与开题国内外研究现状) from verified evidence buses with anti-strawman full-text scanning, zero-orphan LaTeX/BibTeX, and GB/T 7714 Word export. Use when turning verified reviews and locked experiment briefs into Related Work drafts. Do not use for raw literature search or experiment design."
license: MIT
compatibility: "Requires Python >= 3.8 (100% stdlib-only core, zero mandatory third-party packages) and a verified v3.x evidence-lit-review project directory; optionally uses local Pandoc for OMML/three-line-table Word export and pdflatex/bibtex for sandbox compilation checks."
metadata:
  version: "4.2.1"
  author: "overwizard ma (@verwizard)"
  short-description: "CARS positioning, anti-strawman scanning, and dual-genre Related Work compiler"
---

# Evidence Related Work

Use this skill to transform an already-verified `evidence-lit-review` project folder (and optionally a locked `exp_plan/` positioning state) into a publication-ready English LaTeX `Related Work` section (`related_work.tex` + zero-orphan `related_work.bib`) and/or a Chinese opening/thesis chapter (`related_work_zh.md` + optional `.docx`) strictly inside `related_work/`.

## Invocation

Activate by skill name `evidence-related-work` (for example `$evidence-related-work` in Codex, `/evidence-related-work` where slash skills are supported, or automatic routing). Always resolve helper scripts relative to this skill's directory.

## Required boundaries

- **Read-only upstream & exp_plan bus**: Never modify any of the 10 upstream CSV tables, `metadata.json`, `datapackage.json`, `review_draft.md`, or `exp_plan/*`, and never execute training or GPU code. All outputs live strictly inside `related_work/` and `.evidence_state/`.
- **Anti-strawman full-text accountability**: Before locking the outline, run unused-chunk contradiction scanning across `_fulltext_cache/*.full.md` against every Move-2 baseline critique in `positioning_matrix.csv` following [cars-rhetoric-rules.md](references/cars-rhetoric-rules.md). Under `--strict`, unacknowledged high-overlap counter-evidence in uncited limitation/ablation/appendix sections blocks completion.
- **Cryptographic HITL outline sovereignty**: Never infer human approval from a saved file or self-review. After `gate.py --action prepare --gate rw_outline`, you MUST stop and wait for the researcher's next-turn confirmation phrase and decision note before running `gate.py --action approve`.
- **Zero-orphan citations & grounded numbers**: Every `\cite*{key}` in `related_work.tex` must match `related_work.bib` 1-to-1 with zero retractions and zero unverified numeric claims; Chinese prose must follow `GB/T 7714` rules per [dual-genre-gbt2025.md](references/dual-genre-gbt2025.md).

## Workflow

1. Confirm the verified upstream project path, output genre (`latex-paper`, `zh-thesis`, or `both`), whether to bridge an existing locked `exp_plan/`, and target venue/thesis constraints.
2. Scaffold `related_work/` and verify upstream `v3.x` bus health read-only via [scripts/init_related_work.py](scripts/init_related_work.py). Populate `related_work/our_method_brief.md`, the `LECTOR` reasoning logic graph `related_work/reasoning_graph.json`, and the 11-column CARS table `related_work/positioning_matrix.csv`.
3. Run pre-gate unused-chunk anti-strawman scanning (`scripts/related_work_lint.py --scan-unused-only`) and run [scripts/gate.py](scripts/gate.py) (`--action prepare --gate rw_outline`) to generate `related_work/gate_outline_review.md` and record upstream SHA-256 digests, then **pause and wait for researcher confirmation**.
4. In a subsequent turn after the researcher provides `--choice`, `--confirm-phrase`, and `--human-note` (or runs `--strict-tty` directly), run `scripts/gate.py --action approve --gate rw_outline` to lock `related_work/gates/rw_outline.approval.json`.
5. Draft `related_work/related_work.tex` (for `latex-paper` / `both`) and run [scripts/compile_bib_subset.py](scripts/compile_bib_subset.py) (optionally with `--emit-standalone --compile-check`) to generate zero-orphan `related_work.bib` and verify TeX compilation.
6. Draft `related_work/related_work_zh.md` (for `zh-thesis` / `both`) with `GB/T 7714` references and optionally export a three-line-table, dual-font, OMML `.docx` via [scripts/export_docx_thesis.py](scripts/export_docx_thesis.py).
7. Pass the 5-layer deterministic verifier [scripts/related_work_lint.py](scripts/related_work_lint.py) (`--strict` and `--blind-audit`) with zero errors.

## Deliverables

- `related_work/rw_metadata.json`, `related_work/our_method_brief.md`, `related_work/reasoning_graph.json`, `related_work/positioning_matrix.csv`, and `related_work/unused_chunk_scan_report.json`;
- `related_work/gate_outline_review.md` and SHA-256-locked `related_work/gates/rw_outline.approval.json`;
- `related_work/related_work.tex`, zero-orphan `related_work/related_work.bib`, and `related_work/bib_compile_report.json` (`latex-paper` / `both`);
- `related_work/related_work_zh.md`, optional `related_work/related_work_zh.docx`, and `related_work/related_work_lint_report.json` (`zh-thesis` / `both`).
