# 48-Hour MVE Preregistration (`H01`: ShiftSoup-BN)

## 1. LOCK (Hypothesis & Primary Metrics)
We lock candidate `H01` (*Disjoint Shift-Validated Greedy Soup with Source BN Recalibration*). Primary metrics on OfficeHome (4 target domains, fixed full test denominators): mean OOD Top-1 accuracy (%) and Expected Calibration Error (ECE, %).

## 2. FALSIFIABLE (Quantitative Go / Kill / Pivot Criteria)
- **Go**: `H01` improves mean OfficeHome OOD accuracy by >= +0.50 pp over both single-checkpoint `VA+TCV` [3] and uniform `checkpoint-SWAD+BN` [4] without worsening mean ECE.
- **Kill**: `H01` trails uniform `checkpoint-SWAD+BN` on >= 3 of 4 target domains or degrades ECE by > 0.30 pp.
- **Pivot**: If `Kill` triggers, pivot to `H03` (post-soup temperature scaling on disjoint TCV shifts).

## 3. FREEZE (Budget, Seeds & Zero-Target Firewall)
Budget capped at <= 2 GPU-hours on 1x RTX 4090 reusing 12 frozen source-only ResNet-50 checkpoints across 3 seeds. Zero target-domain images or labels are accessed during training, greedy selection, BN recalibration, or inference.

## 4. EXECUTE (Probe Protocol & Receipt Path)
Evaluate all 12 checkpoints on two-fold disjoint VA+TCV shifts, sort descending, greedily add checkpoints when TCV accuracy improves after a 1,024-sample fixed-source BN refresh, and emit `exp_plan/runs/mve_officehome.json`.

## 5. SEPARATE (Exploratory Quarantine)
Any post-hoc shift-family weighting discovered after inspecting target domains is quarantined as `[Exploratory / Post-Hoc]` and excluded from confirmatory claims.
