# Multi-Axis Orthogonal Taxonomy DAG & 100% Coverage Rules

## Table of Contents

- [Why Multi-Axis Taxonomy DAGs Prevent Flat Survey Lists](#why-multi-axis-taxonomy-dags-prevent-flat-survey-lists)
- [1. `taxonomy_dag.json` Schema](#1-taxonomy_dagjson-schema)
- [2. `paper_taxonomy_map.csv` 9-Column Schema](#2-paper_taxonomy_mapcsv-9-column-schema)
- [3. Node Density, Mutual Exclusivity & Balance Gates](#3-node-density-mutual-exclusivity--balance-gates)

---

## Why Multi-Axis Taxonomy DAGs Prevent Flat Survey Lists

Standard LLM-generated surveys often collapse into single-level chronological lists or omit inconvenient baseline studies. Following the `TaxoAdapt` paradigm, `evidence-survey-architect` separates classification into:
1. **Primary Rooted Hierarchy (`primary_axis`)**: A tree of depth `>= 2` whose **leaf nodes** partition 100% of `keep` studies mutually exclusively (`unmapped = 0`, `duplicate_primary = 0`, `non_keep_orphans = 0`).
2. **Orthogonal Secondary Dimensions (`orthogonal_axes`)**: Controlled multi-tag facets (such as input/cropping protocol, target-domain access regime, or failure/uncertainty mechanism) allowing cross-cutting comparative analysis across primary branches.

---

## 1. `taxonomy_dag.json` Schema

```json
{
  "schema_version": "4.2",
  "survey_title_en": "Domain Generalization and Tail-Failure Safety in Monocular Spacecraft Pose Estimation",
  "survey_title_zh": "单目航天器位姿估计域泛化与长尾失败安全综述",
  "primary_axis": {
    "axis_id": "method_paradigm",
    "title_en": "Primary Methodological Paradigm",
    "title_zh": "核心方法论范式",
    "root_id": "ROOT",
    "nodes": [
      {"id": "ROOT", "parent_id": "", "title_en": "All Included Studies", "title_zh": "全部纳入研究"},
      {"id": "B1", "parent_id": "ROOT", "title_en": "Spacecraft Pose Pipelines", "title_zh": "航天器位姿估计路线"},
      {"id": "L01", "parent_id": "B1", "title_en": "Benchmarks & Failure Anatomy", "title_zh": "基准协议与失败解剖"},
      {"id": "L02", "parent_id": "B1", "title_en": "Source-Only Spacecraft DG", "title_zh": "纯源域航天器域泛化"}
    ]
  },
  "orthogonal_axes": {
    "target_access": ["zero_target", "unlabeled_hil_uda", "online_tta", "support_prompted"],
    "input_regime": ["full_frame", "detector_crop", "oracle_gt_roi", "general_cv_cls"]
  }
}
```

- Every node other than `root_id` MUST reference an existing `parent_id` with zero cycles.
- A **primary leaf** is any node in `primary_axis.nodes` that is never referenced as another node's `parent_id`.

---

## 2. `paper_taxonomy_map.csv` 9-Column Schema

```text
record_id,ref_no,cite_key,primary_leaf_id,secondary_tags,paradigm_era,core_operator,evaluation_regime,key_limitation_tag
```

- `record_id`: Exact `keep` study identifier from upstream `screening.csv` (`R01`, `R02`, ...).
- `ref_no` / `cite_key`: Canonical `[N]` and BibTeX key from `reference_map.csv`.
- `primary_leaf_id`: Exact leaf node ID in `taxonomy_dag.json` (internal branch IDs are rejected so every study lands at a concrete leaf).
- `secondary_tags`: Semicolon-separated `axis_key=allowed_value` pairs (e.g., `target_access=zero_target; input_regime=full_frame`), validated against `orthogonal_axes`.
- `paradigm_era`, `core_operator`, `evaluation_regime`, `key_limitation_tag`: Concise analytical descriptors (`<= 120` chars each) rendered directly into `master_comparison_table.tex` and `master_comparison_table_zh.md`.

---

## 3. Node Density, Mutual Exclusivity & Balance Gates

`scripts/check_taxonomy_coverage.py` computes for every node $n$:
- Subtree count $|P(n)|$ and node density $\rho(n) = |P(n)| / |P_{\mathrm{keep}}|$;
- Unmapped residual $\tilde{\rho} = |P_{\mathrm{unmapped}}| / |P_{\mathrm{keep}}|$.

Hard error conditions (`exit 1`):
1. Any cycle or disconnected node in `primary_axis`;
2. `unmapped_keep_ids` non-empty ($\tilde{\rho} > 0$), `duplicate_primary_ids` non-empty, or `orphan_non_keep_ids` non-empty;
3. Any leaf node with `< --min-leaf-size` studies (default `1`, eliminating empty dead-branch headings);
4. Any `secondary_tags` token referencing an undeclared orthogonal axis or value.

Warning conditions (upgraded to `error` only when `--strict` is paired with structural violations; balance skew remains a calibration warning):
- A single leaf holds `> --max-leaf-share` (default `0.60`) of all `keep` studies when `>= 2` leaves and `>= 4` studies exist, signaling an under-decomposed monolith branch.
