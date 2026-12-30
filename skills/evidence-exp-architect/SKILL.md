---
name: evidence-exp-architect
description: "Designs falsifiable research hypotheses, anti-scoop novelty checks, and 48h MVE experiment plans (科研实验方案与开题路线设计) from verified evidence-lit-review buses. Use when turning a completed literature review into novelty-checked hypotheses, preregistered ablations, or thesis proposals. Do not use for unverified ad-hoc brainstorming, literature search from scratch, or prose Related Work drafting."
license: MIT
compatibility: "Requires Python >= 3.8 (100% stdlib-only, zero mandatory third-party packages) and a verified v3.x evidence-lit-review project directory for read-only bus consumption, ClaimNov dual-window anti-scoop probing, SHA-256 HITL cooldown gate locks, log-hash binding, and Fail-Closed linting."
metadata:
  version: "4.2.1"
  author: "overwizard ma (@verwizard)"
  short-description: "Evidence-grounded experiment design, anti-scoop check, and 48h MVE preregistration"
---

# Evidence Exp Architect

Use this skill to transform an already-verified `evidence-lit-review` project folder into a falsifiable experimental blueprint, a 48-hour Minimal Viable Experiment (MVE) preregistration, a human-closed ablation matrix, and an English journal plan or Chinese thesis/opening proposal (`exp_plan/`).

## Invocation

Activate by skill name `evidence-exp-architect` (for example `$evidence-exp-architect` in Codex, `/evidence-exp-architect` where slash skills are supported, or automatic routing). Always resolve helper scripts relative to this skill's directory.

## Required boundaries

- **Read-only upstream bus & paper-only planning**: Never modify any of the 10 upstream CSV tables, `metadata.json`, `datapackage.json`, or `review_draft.md`, and never execute training or GPU inference jobs in the researcher's codebase—this skill authors static experimental design documents and blank preregistered tables inside `exp_plan/` (and `.evidence_state/`). If additional baseline papers are needed, add them through `evidence-lit-review` incremental update first.
- **Anti-anchoring & anti-tweak-trap**: Record the researcher's own domain intuition, closed routes, and GPU/schedule constraints in `exp_plan/human_prior.md` before proposing candidates. Every candidate must anchor to `>= 2` concrete upstream `[N]` full-text locators plus an explicit baseline code/equation modification hook, and must introduce a non-trivial mechanism rather than pure hyperparameter tuning.
- **Cryptographic HITL sovereignty**: Never infer human approval from a saved file, a passing test, or your own reasoning. After `gate.py --action prepare`, you MUST stop and wait for the researcher's next-turn choice, custom confirmation phrase, and hardware/day bounds before running `gate.py --action approve`.
- **Zero unlogged numbers**: Never fabricate or hand-type experimental metrics in `ablation_matrix.csv` or result tables; bind actual JSON/CSV run logs with SHA-256 verification via [scripts/bind_exp_logs.py](scripts/bind_exp_logs.py).

## Workflow

1. Confirm the verified upstream project path, output genre (`latex-paper`, `zh-thesis`, or `both`), available GPUs, timeline, and researcher domain intuition (ask concise questions first if missing).
2. Scaffold `exp_plan/` and verify upstream `v3.x` bus health with [scripts/init_exp_plan.py](scripts/init_exp_plan.py). Populate `exp_plan/human_prior.md` faithfully from the researcher's inputs.
3. Formulate 3–4 orthogonal hypotheses across `>= 2` architectural levels in `exp_plan/candidates.json` following [ideation-protocol.md](references/ideation-protocol.md), decomposing each candidate into 1–4 typed `ClaimNov` claims (`Problem`, `Methodology`, `Resource`, `Result`).
4. Run [scripts/novelty_probe.py](scripts/novelty_probe.py) to execute dual-window anti-scoop retrieval (`0–6` months on arXiv + OpenReview; `6–24` months on OpenAlex + Crossref fallback), writing immutable raw hits and 4-axis Level 1–5 collision assessments to `exp_plan/novelty_audit.json`.
5. Run [scripts/gate.py](scripts/gate.py) (`--action prepare --gate exp_gate1`) to generate the contrastive comparison brief `exp_plan/gate1_candidates.md` and record upstream SHA-256 digests, then **pause and wait for human selection**.
6. In a subsequent turn after the researcher supplies `--choice`, `--confirm-phrase`, `--gpus`, `--max-days`, and `--human-note` (or runs `--strict-tty` directly), run `scripts/gate.py --action approve --gate exp_gate1` to lock `exp_plan/gates/exp_gate1.approval.json`.
7. Author the 5-step 48h MVE preregistration (`exp_plan/mve_preregistration.md`; see [mve-preregistration.md](references/mve-preregistration.md)), populate `exp_plan/ablation_matrix.csv` with protocol-matched controls from `comparison_matrix.csv`, draft `experiment_blueprint.md` and/or `proposal_zh.md` per [templates-dual-mode.md](references/templates-dual-mode.md), and pass [scripts/exp_plan_lint.py](scripts/exp_plan_lint.py) (`--strict` and `--blind-audit`) with zero errors. When MVE or main runs finish, bind log hashes via `scripts/bind_exp_logs.py` and optionally lock `exp_gate2`.

## Deliverables

- `exp_plan/exp_metadata.json`, `exp_plan/human_prior.md`, `exp_plan/candidates.json`, and `exp_plan/novelty_audit.json`;
- `exp_plan/gate1_candidates.md` and SHA-256-locked `exp_plan/gates/exp_gate1.approval.json` (plus optional post-MVE `exp_gate2.approval.json`);
- `exp_plan/mve_preregistration.md` and 12-column `exp_plan/ablation_matrix.csv`;
- `exp_plan/experiment_blueprint.md` (`latex-paper` / `both`), `exp_plan/proposal_zh.md` (`zh-thesis` / `both`), and `exp_plan/exp_plan_lint_report.json`.
