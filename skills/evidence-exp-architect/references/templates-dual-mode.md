# Dual-Mode Blueprint Templates & CLI Reference (`evidence-exp-architect`)

## Table of Contents

- [Dual-Mode Deliverable Contracts](#dual-mode-deliverable-contracts)
- [1. Project Plan Initializer (`init_exp_plan.py`)](#1-project-plan-initializer-init_exp_planpy)
- [2. Dual-Window ClaimNov Anti-Scoop Probe (`novelty_probe.py`)](#2-dual-window-claimnov-anti-scoop-probe-novelty_probepy)
- [3. Cryptographic HITL Cooldown Gate (`gate.py`)](#3-cryptographic-hitl-cooldown-gate-gatepy)
- [4. Deterministic Log-to-Table Binder (`bind_exp_logs.py`)](#4-deterministic-log-to-table-binder-bind_exp_logspy)
- [5. Seven-Gate Experiment Plan Linter (`exp_plan_lint.py`)](#5-seven-gate-experiment-plan-linter-exp_plan_lintpy)

---

## Dual-Mode Deliverable Contracts

- **`--mode latex-paper`** produces `exp_plan/experiment_blueprint.md` containing:
  1. Problem Formulation, Scope & Four-Stage Target-Access Contract;
  2. Locked Hypothesis, Mechanism & Formula-to-Code Specification (citing upstream `[N]` locators);
  3. 48-Hour MVE Summary & Go/Kill/Pivot Triggers;
  4. Protocol-Matched Baselines, Metrics & Fixed-Denominator Tail Audit;
  5. Component Ablation Matrix & Compute Schedule;
  6. Threats to Validity & Cochrane RAISE / PRISMA-AI Assistance Disclosure.
- **`--mode zh-thesis`** produces `exp_plan/proposal_zh.md` containing:
  1. 选题依据与核心科学问题（锚定上游实证矛盾 `[N]`）；
  2. 研究内容、创新机制与代码/公式切入点；
  3. 48 小时最小可行探针（MVE）预注册与止损/转向判据；
  4. 公平基线对照、固定分母评价指标与人工封口消融方案；
  5. 独立外部验证边界、算力排期预算与风险预案；
  6. AI 辅助与人工复核声明（对齐 Cochrane RAISE / PRISMA-AI）。
- **`--mode both`** produces and validates both `experiment_blueprint.md` and `proposal_zh.md` alongside `mve_preregistration.md` and `ablation_matrix.csv`.

---

## 1. Project Plan Initializer (`init_exp_plan.py`)

Verifies upstream `v3.x` bus compatibility (`metadata.json`, `datapackage.json`, 10 CSVs, zero upstream lint errors) without mutating upstream files, and scaffolds `exp_plan/`.

- Flags: `--mode`, `--ai-model`, `--force`

```bash
python scripts/init_exp_plan.py <project_dir> --mode both --ai-model "model-id"
```

---

## 2. Dual-Window ClaimNov Anti-Scoop Probe (`novelty_probe.py`)

Decomposes candidates in `exp_plan/candidates.json` into 1–4 typed claims (`Problem`, `Methodology`, `Resource`, `Result`), queries `0–6` months (arXiv + OpenReview) and `6–24` months (OpenAlex + Crossref fallback), deduplicates against upstream `screening.csv`, scores 4-axis Level 1–5 collision risk, and writes `exp_plan/novelty_audit.json`.

- Flags: `--candidates-file`, `--cutoff-date`, `--recent-months`, `--broad-months`, `--max-hits-per-claim`, `--mailto`, `--offline-fixtures`, `--output`

```bash
python scripts/novelty_probe.py <project_dir> --cutoff-date 2026-12-25 --recent-months 6 --broad-months 24 --max-hits-per-claim 6
```

---

## 3. Cryptographic HITL Cooldown Gate (`gate.py`)

Prepares human-readable candidate comparisons (`exp_plan/gate1_candidates.md`), enforces `>= 15s` cross-turn cooldown plus researcher `--confirm-phrase` and real hardware/schedule bounds (or `--strict-tty`), and writes SHA-256 locks (`exp_plan/gates/exp_gate1.approval.json`, `exp_gate2.approval.json`).

- Flags: `--action`, `--gate`, `--choice`, `--confirm-phrase`, `--gpus`, `--max-days`, `--human-note`, `--reviewer`, `--strict-tty`, `--cooldown-sec`

```bash
python scripts/gate.py <project_dir> --action prepare --gate exp_gate1
# Pause for human review in a separate turn, then approve:
python scripts/gate.py <project_dir> --action approve --gate exp_gate1 --choice H01 --confirm-phrase "phrase" --gpus "1xRTX4060Ti-16GB" --max-days 75 --human-note "Verify G1 joint oracle headroom first before full runs"
python scripts/gate.py <project_dir> --action verify --gate exp_gate1
```

---

## 4. Deterministic Log-to-Table Binder (`bind_exp_logs.py`)

Binds real `.json` or `.csv` experiment logs by SHA-256 into `exp_plan/ablation_matrix.csv` (or `exp_plan/mve_result.json`), renders Markdown/LaTeX result tables, and verifies on-disk log integrity.

- Flags: `--log-file`, `--mapping-json`, `--verify-only`, `--render-md`, `--render-latex`, `--dry-run`

```bash
python scripts/bind_exp_logs.py <project_dir> --log-file runs/mve_metrics.json --mapping-json runs/map.json --render-md exp_plan/results_table.md
python scripts/bind_exp_logs.py <project_dir> --verify-only
```

---

## 5. Seven-Gate Experiment Plan Linter (`exp_plan_lint.py`)

Runs Fail-Closed zero-TOCTOU SHA-256 verification across all upstream and `exp_plan/` artifacts, checking anchors, anti-tweak-trap compliance, dual-window anti-scoop coverage, 5-step MVE preregistration, baseline protocol parity, ablation log hashes, citations, and Cochrane RAISE / PRISMA-AI disclosure.

- Flags: `--mode`, `--strict`, `--blind-audit`, `--output`

```bash
python scripts/exp_plan_lint.py <project_dir> --mode both --strict
python scripts/exp_plan_lint.py <project_dir> --mode both --blind-audit --strict
```
