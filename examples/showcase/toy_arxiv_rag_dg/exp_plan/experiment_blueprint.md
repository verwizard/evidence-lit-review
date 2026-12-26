# Experiment Blueprint: Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (`H01`)

## 1. Problem Formulation & Zero-Target Access Contract
Single-checkpoint source validation correlates poorly with OOD generalization [3], while uniform weight averaging suffers from outlier runs under high learning rates [1] or severe BatchNorm mismatch unless recalibrated on source data [4]. We enforce zero target-domain image or label access across training, ingredient selection, BN refresh, and inference.

## 2. Locked Hypothesis (`H01`) & Formula-to-Code Hook
Grounded in Greedy Soup [1], DiWA shared-basin connectivity [2], disjoint VA+TCV validation [3], and BN-recalibrated SWAD [4], `H01` modifies `domainbed/scripts/sweep_soup.py` to rank and greedily accept shared-init checkpoints using two-fold disjoint shift-crafted validation accuracy evaluated *after* a fixed 1,024-sample source `update_bn` pass.

## 3. 48-Hour MVE & Falsification Triggers
As preregistered in `mve_preregistration.md`, a 2-GPUh post-hoc replay over 12 frozen OfficeHome checkpoints tests whether `H01` exceeds both single `VA+TCV` [3] and uniform `SWAD+BN` [4] by >= +0.50 pp without ECE degradation (`Go`), otherwise triggering `Kill` and pivoting to `H03`.

## 4. Protocol-Matched Baselines & Ablations
All 5 variants (`AB01`–`AB05` in `ablation_matrix.csv`) share the exact same ResNet-50 pretraining, training budget, and fixed target denominators. Experimental numbers remain empty until bound from run JSON logs via `bind_exp_logs.py`.

## 5. AI Assistance & Human Verification Disclosure
Aligned with Cochrane RAISE 2026 and PRISMA-AI guidance, this blueprint was structured with `showcase-fixture-agent` and verified via `novelty_probe.py`, `gate.py`, and `exp_plan_lint.py` (`human_verification_status: pending`).
