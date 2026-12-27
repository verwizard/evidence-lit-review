# Related Work Outline & Anti-Strawman Review (`rw_outline`)

Review the CARS thematic axes, positioning contrasts, and pre-gate Unused-Chunk Anti-Strawman scan below. Approving `rw_outline` only authorizes compiling Related Work text and bibliography files inside `related_work/` (no training or GPU code is executed, and upstream tables plus `exp_plan/` remain strictly read-only).

- **Auto-Bridged Experiment Lock**: `exp_plan/gates/exp_gate1.approval.json` (`choice = H01`: Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (ShiftSoup-BN))
- **Target Method / Scope**: Shift-Crafted Validation Filtered Weight Averaging with Source BN Recalibration (H01)
- **Pre-Gate Unused-Chunk Anti-Strawman Scan**: scanned `5` full-text pairs -> `0` unacknowledged risks, `0` verified bounded nuances.

## 1. CARS Positioning Axes (`positioning_matrix.csv`)

| Axis | Move | Refs | Structural Limitation / Niche | Our Contrastive Wedge | Anti-Strawman Check |
|---|---|---|---|---|---|
| **AX01**: Shared-Basin Weight Averaging and Normalization Alignment | `move2_niche` | [1]; [2]; [4] | Uniform soups fail across high learning-rate barriers and uncalibrated BN statistics drop OfficeHome SWAD accuracy to 48.36% while leaving ECE unimproved. | Our H01 method pre-filters shared-basin checkpoints using disjoint shift-crafted validation before mandatory fixed-source BN recalibration. | `verified_bounded` |
| **AX02**: Zero-Target Source-Only Checkpoint Selection | `move2_niche` | [3]; [4] | Pure source reliability selection collapses to step 0 in 95.6% of runs and single-checkpoint selection retains residual variance compared with BN-recalibrated averaging. | In contrast to single-checkpoint VA+TCV or AC-NC alone our H01 design uses VA+TCV to filter shared-basin candidates fed into BN-recalibrated averaging. | `clear` |

## 2. Pre-Gate Unused-Chunk Anti-Strawman Findings

No uncited high-overlap contradiction passages detected across cached full texts.

## 3. Researcher Confirmation

Reply in the next turn with `--choice APPROVE_OUTLINE`, a custom non-generic `--confirm-phrase`, and a brief `--human-note`.
