# Discourse State Ledger & Unified Mathematical Notation Specification

## Table of Contents

- [Preventing Cross-Section Symbol Collisions in Long Surveys](#preventing-cross-section-symbol-collisions-in-long-surveys)
- [1. `notation_registry.json` Schema](#1-notation_registryjson-schema)
- [2. Deterministic `notation.tex` Compilation](#2-deterministic-notationtex-compilation)
- [3. Drift Detection Rules (`check_notation_drift.py`)](#3-drift-detection-rules-check_notation_driftpy)

---

## Preventing Cross-Section Symbol Collisions in Long Surveys

Across 20–200 papers, different authors use conflicting symbols for identical quantities (for example, $E_{\mathrm{pose}}^{*}$, $S_{\mathrm{pose}}$, $E_s$, and $S_P$ for the SLAB pose score, or $E_R$ vs. $e_q$ for geodesic orientation error). Following the `MetaWriter` Discourse State Ledger (DSL) design, `evidence-survey-architect` locks a single canonical macro vocabulary **before** prose drafting begins.

---

## 1. `notation_registry.json` Schema

```json
{
  "schema_version": "4.2",
  "macros": [
    {
      "macro_name": "\\PoseScore",
      "latex_expansion": "E^{*}_{\\mathrm{pose}}",
      "semantic_meaning": "Calibration-deadbanded SLAB composite pose score",
      "domain_unit": "dimensionless",
      "introduced_in_section": 2
    },
    {
      "macro_name": "\\RotErr",
      "latex_expansion": "E_R",
      "semantic_meaning": "SO(3) geodesic orientation error",
      "domain_unit": "deg",
      "introduced_in_section": 2
    }
  ],
  "paper_symbol_mappings": [
    {
      "record_id": "R51",
      "source_symbol": "S_{pose}",
      "unified_macro": "\\PoseScore",
      "note": "PRG-GDRNet denotes the SLAB pose score as S_pose"
    }
  ],
  "acronyms": [
    {
      "short": "HIL",
      "full_en": "hardware-in-the-loop",
      "full_zh": "硬件在环",
      "introduced_in_section": 1
    }
  ],
  "forbidden_raw_patterns": [
    {
      "pattern": "\\bE_\\{?pose\\}?\\^\\*",
      "replacement_macro": "\\PoseScore",
      "reason": "Use unified macro \\PoseScore instead of raw ad-hoc E_pose^*"
    }
  ]
}
```

---

## 2. Deterministic `notation.tex` Compilation

Running `scripts/check_notation_drift.py <project_dir> --emit-tex` validates balanced braces and unique macro identifiers (`^\\[A-Za-z][A-Za-z0-9]*$`) and writes `survey/notation.tex` using `\providecommand{\MacroName}{...}` so `survey/survey.tex` and `survey/master_comparison_table.tex` share one identical mathematical header via `\input{notation.tex}`.

---

## 3. Drift Detection Rules (`check_notation_drift.py`)

When invoked with `--scan-drafts`, the verifier deterministically audits `survey/survey.tex` and `survey/survey_zh.md`:

1. **Missing Macro Header Inclusion (`error`)**: `survey/survey.tex` must load `\input{notation.tex}` (or `\input{notation}`) prior to its first `\subsection` or registered macro call.
2. **Inline Homograph Redefinition (`error`)**: Any `\newcommand`, `\renewcommand`, or `\def\` inside `survey/survey.tex` prose is blocked; all custom macros must live in `notation_registry.json` -> `notation.tex`.
3. **Forbidden Raw-Symbol Drift (`error`)**: Any regex in `forbidden_raw_patterns` matching `survey.tex` (outside `%` comments) or math spans in `survey_zh.md` triggers an immediate drift error naming the required `replacement_macro`.
4. **Use-Before-Definition (`error` / `warning`)**:
   - Sections in `survey.tex` (`\section{...}`) and `survey_zh.md` (`### ...` or `## ...`) are numbered `1..K` in document order.
   - Using a registered `\MacroName` in section `s < introduced_in_section` raises a `use_before_definition` **error**.
   - Using a registered acronym `short` before its `full_en` (in `.tex`) or `full_zh`/`full_en` (in `.md`) expansion—or omitting the full expansion altogether—raises a warning (upgraded to `error` under `--strict` when the full expansion never appears).
