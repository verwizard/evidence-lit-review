# Evidence-Grounded Ideation & Dual-Window Anti-Scoop Protocol

## Table of Contents

1. [Pre-AI Human Prior Externalization](#1-pre-ai-human-prior-externalization)
2. [Evolution-Chain & Formula-to-Code Anchoring](#2-evolution-chain--formula-to-code-anchoring)
3. [Orthogonality Levels & Anti-Tweak-Trap Filter](#3-orthogonality-levels--anti-tweak-trap-filter)
4. [ClaimNov Typed-Claim Decomposition & 5-Level Collision Rubric](#4-claimnov-typed-claim-decomposition--5-level-collision-rubric)
5. [JSON Schema for `candidates.json`](#5-json-schema-for-candidatesjson)

---

## 1. Pre-AI Human Prior Externalization

Before generating or ranking any AI hypotheses, record the researcher's raw intuition and hard boundaries in `exp_plan/human_prior.md`:
- **Domain intuition & suspected failure mechanism** (2–4 sentences in the researcher's own words, preventing premature anchoring on generic LLM tropes);
- **Closed or paused routes** (prior negative trials or out-of-scope directions that must not be resurrected);
- **Hardware & calendar envelope** (exact GPU model/VRAM, maximum total GPU-hours, and target submission or defense window);
- **Target evaluation boundary** (for example zero-target domain generalization vs target-access adaptation, and external blind-validation datasets).

`gate.py --action prepare` refuses to prepare Gate 1 if `human_prior.md` still contains unedited `<RECORD_...>` angle-bracket template markers.

---

## 2. Evolution-Chain & Formula-to-Code Anchoring

To defeat the "Novel-but-Empty" ideation-execution gap (abstract `A + B` stitching that collapses during implementation), every candidate hypothesis in `exp_plan/candidates.json` MUST carry two concrete anchors:

1. **Empirical Failure Anchors (`empirical_anchors`, `>= 2` entries)**:
   - Each entry binds an upstream `ref_no` (`[N]` in `reference_map.csv`), `record_id`, a full-text `locator` (section, page, table, or figure — never abstract-only), and the specific `failure_mode` or unresolved conflict from `evidence_table.csv` / `conflict_matrix.csv`.
2. **Formula-to-Code Hook (`code_or_math_anchor`)**:
   - Names the concrete `baseline_ref` (`[N]`), `repo_or_module` (specific repository module, pipeline stage, or algorithmic block), `equation_or_hook` (the exact loss, normalization statistic, peak decoder, or PnP/solver step), and the exact `intervention` to be implemented.

---

## 3. Orthogonality Levels & Anti-Tweak-Trap Filter

`candidates.json` must propose **`>= 3` candidates** spanning **`>= 2` distinct `orthogonality_level` values**:

- `L1_selection_or_diagnostic`: Checkpoint selection, shift-crafted validation, subgroup risk auditing, or retrospective oracle headroom verification without changing training loss.
- `L2_training_or_objective`: Staged curriculum dynamics, gradient/representation coordination, shared-basin weight averaging with BN recalibration, or domain-randomization schedules.
- `L3_representation_or_solver`: Architecture/head structure, multi-peak correspondence decoding, geometric reprojection consistency, or calibrated fault-rejection gating.

Every candidate must declare a valid `new_mechanism_class` (enforced by `exp_plan_lint.py` to block `Tweak Trap` proposals that merely sweep scalar loss weights, learning rates, or thresholds without a new signal, state, selection criterion, or structural mechanism):
- `diagnostic_or_selection_criterion`
- `training_dynamics_or_curriculum`
- `weight_space_or_bn_calibration`
- `representation_or_architecture`
- `geometric_or_solver_constraint`
- `uncertainty_or_rejection_rule`

---

## 4. ClaimNov Typed-Claim Decomposition & 5-Level Collision Rubric

Whole-abstract similarity search suffers from both high false-kill rates on incremental science and blind spots on recent preprints. `novelty_probe.py` implements the `ClaimNov` + `Scoop-Check` protocol:

1. **Typed Claim Decomposition (`1–4` claims per candidate)**:
   - `Problem` (weight `0.4`): New failure diagnosis, protocol confound, or problem formulation;
   - `Result` (weight `0.3`): New empirical law, oracle bound, or falsification finding;
   - `Methodology` (weight `0.2`): Specific algorithmic mechanism, selection rule, or solver/gating operator;
   - `Resource` (weight `0.1`): New benchmark split, diagnostic probe cohort, or protocol suite.
2. **Dual Time-Window Retrieval**:
   - **Recent Window (`0–6` months before cutoff)**: Queries **arXiv** and **OpenReview** to surface fresh preprints and active conference submissions;
   - **Broad Window (`6–24` months before cutoff)**: Queries **OpenAlex** (with automatic **Crossref** fallback on HTTP `429`) to ensure cross-venue recall.
3. **Five-Level Collision Scale across 4 Axes (`problem`, `mechanism`, `insight`, `domain`)**:
   - **Level 1 (Full Scoop — Block)**: All 4 axes overlap with an existing paper (`pivot_required: true`; `exp_plan_lint.py` blocks approving a Level 1 candidate without an explicit mechanism pivot);
   - **Level 2 (High Mechanism Overlap — Pivot Recommended)**: Core `mechanism` + `problem` overlap (`pivot_required: true`);
   - **Level 3 (Partial Neighbor Overlap)**: Shared problem and high-level family, but distinct mechanism or insight (must include the neighbor as a mandatory baseline or contrast);
   - **Level 4 (Cross-Domain Precedent)**: Similar mathematical/selection idea in general ML/CV, never adapted to the target domain's physical/solver constraints;
   - **Level 5 (Clear Airspace)**: Zero close mechanism overlap across both windows.

---

## 5. JSON Schema for `candidates.json`

```json
[
  {
    "candidate_id": "H01",
    "title": "Concise hypothesis title",
    "orthogonality_level": "L1_selection_or_diagnostic",
    "new_mechanism_class": "diagnostic_or_selection_criterion",
    "target_gap_ids": ["G1", "G3"],
    "core_hypothesis": "Falsifiable causal or comparative statement.",
    "empirical_anchors": [
      {"ref_no": "[3]", "record_id": "R03", "locator": "Table 3, p. 10", "failure_mode": "..."},
      {"ref_no": "[19]", "record_id": "R70", "locator": "Sec. 4.1, Table 1", "failure_mode": "..."}
    ],
    "code_or_math_anchor": {
      "baseline_ref": "[3]",
      "repo_or_module": "core/engine/inference.py",
      "equation_or_hook": "Post-training checkpoint pool & validation scorer",
      "intervention": "Compute pose-preserving radiometric/geometric subgroup risk over frozen checkpoints"
    },
    "typed_claims": [
      {
        "claim_id": "H01-C1",
        "dimension": "Methodology",
        "importance": 1.0,
        "statement": "Zero-target geometric-prior subgroup checkpoint selection on single-source synthetic pose models.",
        "search_queries": ["spacecraft pose estimation checkpoint selection domain generalization"]
      }
    ],
    "mve_48h_sketch": "Zero-GPU / <8 GPUh retrospective audit on existing checkpoints.",
    "estimated_gpu_hours": "120-180 GPUh",
    "primary_risk": "Joint oracle headroom between target domains may be near zero."
  }
]
```
