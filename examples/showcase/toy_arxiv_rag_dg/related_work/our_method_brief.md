# Target Paper Method Brief & Positioning Scope (Auto-Bridged from `exp_plan/`)

- **Bridged Gate Lock**: `exp_plan/gates/exp_gate1.approval.json` (`choice = H01`)
- **Locked Direction Title**: Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (ShiftSoup-BN)
- **Mechanism Class / Level**: `diagnostic_or_selection_criterion` (`L1_selection_or_diagnostic`)
- **Hardware / Schedule Envelope**: `1xRTX4090-24GB`, `14` days

## 1. Core Falsifiable Positioning Hypothesis
Selecting greedy soup ingredients via disjoint VA+TCV validation followed by fixed-source BN recalibration beats both uniform SWAD+BN and single-checkpoint VA+TCV on OOD accuracy and ECE.

## 2. Formula-to-Code Mechanism Boundary
- **Baseline Anchor**: [1] (`domainbed/scripts/sweep_soup.py`)
- **Intervention**: Score greedy soup candidates on disjoint VA+TCV shifts and run 1,024-sample source BN recalibration before acceptance

## 3. Anchored Upstream Empirical Failure Modes
- [1] (`R01`, Sec. 4 Table 1, p. 5): In-domain greedy soup leaves shift calibration unimproved.
- [3] (`R03`, Sec. 4.1 Table 1, p. 5): VA+TCV selects only a single model rather than a variance-reduced soup.
- [4] (`R04`, App. D.1 Table D.1): Uncalibrated weight averaging collapses BN statistics to 48.36%.

## 4. Explicit Non-Claims & Protocol Quarantine
- Strictly maintains four-stage zero-target protocol separation; never directly ranks target-access UDA/TTA or oracle-crop shortcuts against full-frame source-only baselines.
- Paper-only Related Work compilation grounded strictly on verified upstream full-text caches; no fabricated experimental observations.
