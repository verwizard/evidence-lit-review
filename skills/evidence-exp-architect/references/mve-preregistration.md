# 48-Hour MVE Preregistration, Human-Closed Ablations & Log-Binding Protocol

## Table of Contents

1. [Five-Step Computational Preregistration Contract](#1-five-step-computational-preregistration-contract)
2. [48-Hour Minimal Viable Experiment (MVE) Go / Kill / Pivot Rules](#2-48-hour-minimal-viable-experiment-mve-go--kill--pivot-rules)
3. [Protocol-Matched Baselines & Human-Closed Ablation Matrix](#3-protocol-matched-baselines--human-closed-ablation-matrix)
4. [Anti-FABSCORE Log-to-Table Cryptographic Binding](#4-anti-fabscore-log-to-table-cryptographic-binding)

---

## 1. Five-Step Computational Preregistration Contract

To prevent post-hoc narrative fitting and silent specification shopping, `exp_plan/mve_preregistration.md` MUST contain five explicit headings (`LOCK`, `FALSIFIABLE`, `FREEZE`, `EXECUTE`, `SEPARATE`):

1. **`LOCK` (Locked Hypothesis, Fixed Denominators & Primary Metrics)**:
   - Restate the exact `choice` (`Hxx`) locked in `exp_plan/gates/exp_gate1.approval.json`;
   - Fix evaluation denominators (for example full-set catastrophic error rate + refusal rate + accepted-subset error) and primary tolerance bounds before inspecting new runs.
2. **`FALSIFIABLE` (Quantitative Go / Kill / Pivot Decision Table)**:
   - State exact numerical or directional `Go` criteria (minimum meaningful effect without degrading acceptance coverage or violating source tolerance);
   - State exact `Kill` criteria (null effect, cross-domain risk transfer, or gain achieved solely by inflating rejections);
   - Name the pre-committed `Pivot` fallback candidate from `candidates.json` if `Kill` triggers.
3. **`FREEZE` (Budget, Seed & Leakage Firewall)**:
   - Fix the 48-hour MVE compute cap (GPU-hours / wall-clock hours), exact random seeds, checkpoint/data pairing, and four-stage target-access rules (`train`, `select`, `calibrate`, `infer`).
4. **`EXECUTE` (Exact MVE Execution Steps & Artifacts)**:
   - Specify the cheapest decisive probe capable of falsifying the core mechanism (for example reusing archived per-frame predictions or running a paired 2-arm probe from identical `epoch0` weights) and the JSON/CSV receipt path it emits.
5. **`SEPARATE` (Exploratory Post-Hoc Quarantine Rule)**:
   - Declare that any unplanned metric, threshold tweak, or subgroup discovered during MVE inspection must be labeled `[Exploratory / Post-Hoc]` and validated on an independent trajectory or blind holdout before becoming a headline paper claim.

---

## 2. 48-Hour Minimal Viable Experiment (MVE) Go / Kill / Pivot Rules

- **Feasibility-First Principle**: Never commit 100+ GPU-hours of multi-seed full training until the 48-hour MVE verifies both (a) physical/oracle headroom exists and (b) the proposed proxy signal separates good from catastrophic states on source or diagnostic archives.
- **Post-MVE Gate (`exp_gate2`, Optional)**: Once the 48h MVE finishes, record raw metrics via `bind_exp_logs.py` into `exp_plan/mve_result.json` and lock the `Go` / `Kill` / `Pivot` transition with `gate.py --action approve --gate exp_gate2`.

---

## 3. Protocol-Matched Baselines & Human-Closed Ablation Matrix

Empirical benchmarks (`AblationBench`) demonstrate that automated planners recover at most ~45% of reviewer-critical ablations without human closure. Therefore, `exp_plan/ablation_matrix.csv` uses a 12-column schema with explicit human closure tracking:

```text
ablation_id,component_or_factor,variant_name,hypothesis_tested,held_constant,primary_metric,expected_direction,log_source_path,log_sha256,observed_value,human_closed,notes
```

Mandatory design rules enforced by `exp_plan_lint.py`:
- **Protocol parity**: All baselines and ablations compared in the same block must match input regime (for example never mix oracle GT-RoI crops with full-frame or real-detector crops, and never mix target-access UDA/TTA with zero-target DG without explicit upper-bound quarantine).
- **Upstream comparator coverage**: Strong comparable or partially comparable baselines identified in upstream `comparison_matrix.csv` for the chosen route must be represented or explicitly bounded.
- **Equal-capacity / equal-budget controls**: Pair structural or grouping interventions against matched-capacity / matched-group-count non-specialized controls (for example matched random grouping, non-geometric difficulty grouping, and fixed-source BN-recalibrated weight averaging).
- **Honest `human_closed` status**: Initialize rows with `human_closed = "pending"` until the human researcher reviews component coverage and sets `human_closed = "true"`.

---

## 4. Anti-FABSCORE Log-to-Table Cryptographic Binding

To eliminate prose-to-log numeric fabrication:
- Before experiments run, leave `observed_value`, `log_source_path`, and `log_sha256` empty (`""`) in `ablation_matrix.csv`.
- `exp_plan_lint.py` raises a **hard `error`** if any row in `ablation_matrix.csv` populates `observed_value` without a valid relative `log_source_path` and 64-character hexadecimal `log_sha256`.
- When runs complete, populate `observed_value` exclusively via `scripts/bind_exp_logs.py`, and run `scripts/bind_exp_logs.py <project_dir> --verify-only` to re-verify on-disk log hashes before manuscript drafting.
