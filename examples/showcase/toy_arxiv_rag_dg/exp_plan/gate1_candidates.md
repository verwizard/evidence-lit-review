# Gate 1 Contrastive Candidate Review (`exp_gate1`)

Review the evidence-anchored hypotheses and live dual-window anti-scoop findings below. Select one candidate and provide your custom confirmation phrase, hardware envelope, and execution note in the next turn.

| ID | Orthogonality Level | Mechanism Class | ClaimNov Score | Worst External Collision | 48h MVE Sketch | Full Compute |
|---|---|---|---|---|---|---|
| **H01**: Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (ShiftSoup-BN) | `L1_selection_or_diagnostic` | `diagnostic_or_selection_criterion` | `1.0` | `Level 5` | 2-GPUh post-hoc replay on 12 saved OfficeHome ResNet-50 checkpoints. | 18 GPUh |
| **H02**: Shared-Head Cosine-Barrier Warmup for Multi-Run Mode Connectivity | `L2_training_or_objective` | `training_dynamics_or_curriculum` | `1.0` | `Level 5` | 6-GPUh 2-run interpolation barrier check on OfficeHome. | 24 GPUh |
| **H03**: Post-Soup Temperature Scaling on Disjoint Shift-Crafted Validation | `L3_representation_or_solver` | `uncertainty_or_rejection_rule` | `1.0` | `Level 5` | 1-GPUh post-hoc logit calibration on saved checkpoints. | 12 GPUh |

## H01: Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (ShiftSoup-BN)

- **Core Falsifiable Hypothesis**: Selecting greedy soup ingredients via disjoint VA+TCV validation followed by fixed-source BN recalibration beats both uniform SWAD+BN and single-checkpoint VA+TCV on OOD accuracy and ECE.
- **Upstream Empirical Failure Anchors**: [1] (`R01`, Sec. 4 Table 1, p. 5): In-domain greedy soup leaves shift calibration unimproved.; [3] (`R03`, Sec. 4.1 Table 1, p. 5): VA+TCV selects only a single model rather than a variance-reduced soup.; [4] (`R04`, App. D.1 Table D.1): Uncalibrated weight averaging collapses BN statistics to 48.36%.
- **Formula-to-Code Hook**: Baseline [1] -> `domainbed/scripts/sweep_soup.py` (Greedy ingredient acceptance loop + torch.optim.swa_utils.update_bn) -> Score greedy soup candidates on disjoint VA+TCV shifts and run 1,024-sample source BN recalibration before acceptance
- **Closest External Anti-Scoop Hits**: Level 5 [recent_0_6m/arXiv]: *Orthogonal Adapter Merging for Vision Models* (2026)
- **Primary Failure Risk**: Greedy filtering on shift validation could over-prune diverse checkpoints.

## H02: Shared-Head Cosine-Barrier Warmup for Multi-Run Mode Connectivity

- **Core Falsifiable Hypothesis**: Freezing shared linear-probe heads during high-LR warmup prevents mode-connectivity barriers across diverse augmentation runs.
- **Upstream Empirical Failure Anchors**: [2] (`R02`, Sec. 5 Table 1, p. 7): Random head initialization breaks DiWA linear mode connectivity.; [1] (`R01`, App. B Fig. B.2): High learning-rate runs degrade uniform soup.
- **Formula-to-Code Hook**: Baseline [2] -> `diwa/train_LP_FT.py` (Two-stage LP-FT optimizer param_groups) -> Freeze linear head for first 20% steps while ramping backbone LR
- **Closest External Anti-Scoop Hits**: Level 5 [recent_0_6m/arXiv]: *Orthogonal Adapter Merging for Vision Models* (2026)
- **Primary Failure Risk**: Already partially covered by standard LP-FT.

## H03: Post-Soup Temperature Scaling on Disjoint Shift-Crafted Validation

- **Core Falsifiable Hypothesis**: Fitting a single temperature scalar on disjoint VA+TCV shifts after BN-recalibrated weight averaging closes the OOD ECE gap.
- **Upstream Empirical Failure Anchors**: [1] (`R01`, Sec. 4, p. 5): Model soups do not improve ECE calibration.; [4] (`R04`, Sec. 4 Table 1): In-domain reliability selection collapses to step 0.
- **Formula-to-Code Hook**: Baseline [3] -> `eval/calibration_head.py` (Logit temperature scaling T* on disjoint shift folds) -> Optimize NLL temperature on disjoint TCV validation folds post-BN refresh
- **Closest External Anti-Scoop Hits**: Level 5 [recent_0_6m/arXiv]: *Orthogonal Adapter Merging for Vision Models* (2026)
- **Primary Failure Risk**: Limited standalone methodological novelty.
