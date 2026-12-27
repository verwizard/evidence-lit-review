# CARS Positioning, Reasoning Logic Graph & Anti-Strawman Protocol

## Table of Contents

1. [Method Brief & Auto-Bridging `exp_plan/`](#1-method-brief--auto-bridging-exp_plan)
2. [LECTOR Reasoning Logic Graph (`reasoning_graph.json`)](#2-lector-reasoning-logic-graph-reasoning_graphjson)
3. [CARS Positioning Matrix (`positioning_matrix.csv`)](#3-cars-positioning-matrix-positioning_matrixcsv)
4. [Unused-Chunk Anti-Strawman Contradiction Scan](#4-unused-chunk-anti-strawman-contradiction-scan)
5. [Anti-Laundry-List Syntax & Move-3 Closure Rules](#5-anti-laundry-list-syntax--move-3-closure-rules)

---

## 1. Method Brief & Auto-Bridging `exp_plan/`

Before drafting any Related Work prose, lock the target paper's problem scope, key mechanism, and contrastive contribution boundaries in `related_work/our_method_brief.md`:

- **Auto-bridged mode (default when `exp_plan/gates/exp_gate1.approval.json` exists)**: `init_related_work.py` reads the locked `choice` (`Hxx`) and its hypothesis, formula-to-code hook, and controls from `exp_plan/` read-only, pre-populating `our_method_brief.md` and binding `exp_plan/gates/exp_gate1.approval.json` inside `rw_outline.approval.json`.
- **Standalone mode (`--no-bridge-exp-plan` or no `exp_plan/`)**: Record the target paper's method overview, 2–3 core positioning claims, and explicit non-claims directly in `our_method_brief.md` (removing all `<RECORD_...>` markers before Gate preparation).

---

## 2. LECTOR Reasoning Logic Graph (`reasoning_graph.json`)

Following `LECTOR` (`arXiv:2605.25964`), prevent disconnected literature summaries by first encoding the logical backbone connecting upstream evidence to our method in `related_work/reasoning_graph.json`:

```json
{
  "schema_version": "4.1",
  "target_method_title": "Concise title of our method or hypothesis",
  "nodes": [
    {
      "id": "N1",
      "role": "premise",
      "statement": "Empirical territory established across cited studies.",
      "supporting_refs": ["[1]", "[3]"]
    },
    {
      "id": "N2",
      "role": "limitation",
      "statement": "Structural failure or evaluation confound shared by prior lines.",
      "supporting_refs": ["[2]", "[4]"]
    },
    {
      "id": "N3",
      "role": "wedge",
      "statement": "How our method resolves the structural limitation without target leakage.",
      "supporting_refs": ["[3]", "[19]"]
    }
  ],
  "edges": [
    {"source": "N1", "target": "N2", "inference_type": "abduction"},
    {"source": "N2", "target": "N3", "inference_type": "deduction"}
  ],
  "subsection_plan": [
    {
      "axis_id": "AX01",
      "title_en": "Zero-Target Domain Generalization",
      "title_zh": "纯源域域泛化方法",
      "node_ids": ["N1", "N2", "N3"],
      "target_refs": ["[1]", "[3]", "[5]"]
    }
  ]
}
```

Allowed `role` values: `premise`, `limitation`, `wedge`, `contribution`. Allowed `inference_type` values: `deduction`, `abduction`, `induction`.

---

## 3. CARS Positioning Matrix (`positioning_matrix.csv`)

Every thematic axis in `related_work/positioning_matrix.csv` uses 11 controlled columns:

```text
axis_id,axis_title,cars_move,target_refs,record_ids,shared_strength,structural_limitation_or_niche,evidence_locators,our_contrastive_wedge,unused_chunk_check,acknowledged_boundary
```

Controlled vocabularies enforced by `related_work_lint.py`:
- `cars_move`: `move1_territory`, `move2_niche`, `move3_occupy`
- `unused_chunk_check`: `pending`, `clear`, `verified_bounded`, `unacknowledged_contradiction_risk`
- Every row must bind valid upstream `target_refs` (`[N]` in `reference_map.csv`), matching `record_ids`, and full-text `evidence_locators` (explicit section, page, table, or figure — never abstract-only).

---

## 4. Unused-Chunk Anti-Strawman Contradiction Scan

To block cherry-picked strawman attacks (claiming a baseline "ignores X" when that baseline actually analyzed or mitigated X in its `Limitations`, `Ablation`, `Discussion`, or `Appendix` section):

1. Run `scripts/related_work_lint.py <project_dir> --scan-unused-only` (also triggered automatically by `gate.py --action prepare --gate rw_outline`).
2. For every row in `positioning_matrix.csv` carrying a critique in `structural_limitation_or_niche`, the scanner loads `_fulltext_cache/<record_id>.full.md` (or `.md`), excludes sections explicitly cited in `evidence_locators`, and checks uncited high-risk sections (`Limitations`, `Discussion`, `Ablation`, `Appendix`, `Experiments`, `局限`, `讨论`, `消融`, `附录`) for high concept overlap combined with mitigation/handling cues.
3. Findings are written to `related_work/unused_chunk_scan_report.json` and surfaced inside `related_work/gate_outline_review.md` before human approval.
4. **Honest Resolution Policy**:
   - If the baseline actually addressed the point, revise `structural_limitation_or_niche` and cite that exact section in `evidence_locators`;
   - If the baseline only partially addressed it under narrower conditions (e.g., GT-RoI crops or target-domain access), record the exact scope qualifier in `acknowledged_boundary` and set `unused_chunk_check = verified_bounded`;
   - Under `--strict`, any flagged row still left without `verified_bounded` + non-empty `acknowledged_boundary` raises a blocking **`error`**.

---

## 5. Anti-Laundry-List Syntax & Move-3 Closure Rules

- **No paper-by-paper laundry lists**: Group studies by methodological axis, evaluation protocol, or failure mechanism rather than reciting summaries one paper per sentence. `related_work_lint.py` flags paragraphs with `>= 3` consecutive single-paper lead sentences (`Author et al. \cite{k}...` or `某学者等 [1] 提出...`) lacking multi-paper synthesis.
- **Mandatory Move-3 subsection closing wedge**: Every thematic `\subsection{...}` in `related_work.tex` and `### ...` in `related_work_zh.md` must close with an explicit contrastive sentence anchoring back to our method's boundary (`In contrast`, `Unlike`, `Different from`, `Our`, `相比之下`, `不同于`, `针对上述`, `本文`, `本课题`).
- **Landmark coverage check**: Cross-checks `evidence_matrix_by_route.csv` and `bibliometrics.csv` so high-impact (`CCF-A` or top-cited) upstream works are not silently dropped from covered themes.
