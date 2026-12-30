---
name: evidence-survey-architect
description: "Compiles high-density academic surveys and thesis review chapters (顶刊综述与学位论文系统综述架构) from verified evidence buses with 100%-coverage taxonomy DAGs, zero-drift math notation macros, cross-page LaTeX longtables, and GB/T 7714 Word export. Use when building multi-axis surveys or comprehensive comparison tables. Do not use for short Related Work sections or raw search."
license: MIT
compatibility: "Requires Python >= 3.8 (100% stdlib-only core, zero mandatory third-party packages) and a verified v3.x evidence-lit-review project directory; optionally uses local pdflatex/xelatex + bibtex for atomic cross-page longtable compilation checks and Pandoc for OMML/three-line-table Word export."
metadata:
  version: "4.2.0"
  author: "overwizard ma (@verwizard)"
  short-description: "Multi-axis taxonomy DAG, notation ledger, and cross-page Survey longtable compiler"
---

# Evidence Survey Architect

Use this skill to transform an already-verified `evidence-lit-review` project folder into a high-density English academic Survey (`survey.tex` + `notation.tex` + cross-page `master_comparison_table.tex` + zero-orphan `survey.bib`) and/or a comprehensive Chinese survey or dissertation review chapter (`survey_zh.md` + optional `.docx`) strictly inside `survey/`.

## Invocation

Activate by skill name `evidence-survey-architect` (for example `$evidence-survey-architect` in Codex, `/evidence-survey-architect` where slash skills are supported, or automatic routing). Always resolve helper scripts relative to this skill's directory.

## Required boundaries

- **Read-only upstream & sibling stages**: Never modify any of the 10 upstream CSV tables, `metadata.json`, `datapackage.json`, `review_draft.md`, `exp_plan/*`, or `related_work/*`, and never execute training or GPU code. All outputs live strictly inside `survey/` and `.evidence_state/`.
- **100% mutually-exclusive taxonomy & corpus coverage**: Every `keep` study in upstream `screening.csv` must map to exactly one primary leaf in `survey/taxonomy_dag.json` (`unmapped = 0`, `duplicates = 0`, `orphans = 0`) per [taxonomy-dag-guide.md](references/taxonomy-dag-guide.md), appear in the master comparison table, and be cited in the survey prose.
- **Zero-drift mathematical notation**: Lock unified macros in `survey/notation_registry.json` and compile `survey/notation.tex` per [notation-dsl-spec.md](references/notation-dsl-spec.md). Inline prose macro redefinitions, forbidden raw ad-hoc symbols, and use-before-definition drifts are blocked.
- **Cryptographic HITL architecture sovereignty**: After `gate.py --action prepare --gate survey_architecture`, you MUST stop and wait for the researcher's next-turn confirmation phrase and rationale note before running `gate.py --action approve`.
- **Data-typesetting decoupled master tables**: Never hand-write large LaTeX comparison tables. Always compile cross-page `longtable` artifacts deterministically via `compile_master_table.py` per [master-longtable-spec.md](references/master-longtable-spec.md).

## Workflow

1. Confirm the verified upstream project path, output genre (`latex-survey`, `zh-survey`, or `both`), primary taxonomy hierarchy, and mathematical notation scope.
2. Scaffold `survey/` and verify upstream `v3.x` bus health read-only via [scripts/init_survey.py](scripts/init_survey.py). Refine `survey/taxonomy_dag.json`, `survey/paper_taxonomy_map.csv`, `survey/notation_registry.json`, and `survey/master_table_spec.json`.
3. Validate 100% taxonomy coverage with [scripts/check_taxonomy_coverage.py](scripts/check_taxonomy_coverage.py) and generate `survey/notation.tex` with [scripts/check_notation_drift.py](scripts/check_notation_drift.py) (`--emit-tex`).
4. Run [scripts/gate.py](scripts/gate.py) (`--action prepare --gate survey_architecture`) to render `survey/gate_architecture_review.md` and snapshot upstream + architecture SHA-256 digests, then **pause and wait for researcher confirmation**.
5. In a subsequent turn after the researcher provides `--choice`, `--confirm-phrase`, and `--human-note` (or runs `--strict-tty` directly), run `scripts/gate.py --action approve --gate survey_architecture` to lock `survey/gates/survey_architecture.approval.json`.
6. Deterministically compile `survey/master_comparison_table.tex`, `survey/master_comparison_table_zh.md`, and `survey/survey.bib` via [scripts/compile_master_table.py](scripts/compile_master_table.py) (with `--compile-check` when a local TeX engine is available), then draft `survey/survey.tex` and/or `survey/survey_zh.md` and re-run `compile_master_table.py` to finalize `survey.bib`.
7. Pass the 5-layer deterministic verifier [scripts/survey_lint.py](scripts/survey_lint.py) (`--strict` and `--blind-audit`; optionally `--export-docx --verify-xml` for Chinese Word export) with zero errors.

## Deliverables

- `survey/survey_metadata.json`, `survey/taxonomy_dag.json`, `survey/paper_taxonomy_map.csv`, `survey/notation_registry.json`, `survey/notation.tex`, and `survey/master_table_spec.json`;
- `survey/gate_architecture_review.md` and SHA-256-locked `survey/gates/survey_architecture.approval.json`;
- `survey/master_comparison_table.tex`, `survey/survey.tex`, zero-orphan `survey/survey.bib`, and `survey/master_table_report.json` (`latex-survey` / `both`);
- `survey/master_comparison_table_zh.md`, `survey/survey_zh.md`, optional `survey/survey_zh.docx`, and `survey/survey_lint_report.json` (`zh-survey` / `both`).
