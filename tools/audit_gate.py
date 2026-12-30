#!/usr/bin/env python3
"""Blank-context read-only cross-skill deterministic auditor for evidence-research-skills (lit + exp + rw + survey)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LIT_LINT = REPO_ROOT / "skills" / "evidence-lit-review" / "scripts" / "review_lint.py"
EXP_LINT = REPO_ROOT / "skills" / "evidence-exp-architect" / "scripts" / "exp_plan_lint.py"
RW_LINT = REPO_ROOT / "skills" / "evidence-related-work" / "scripts" / "related_work_lint.py"
SURVEY_LINT = REPO_ROOT / "skills" / "evidence-survey-architect" / "scripts" / "survey_lint.py"


def _run_json_linter(script: Path, project: Path, *, strict: bool) -> tuple[int, dict[str, object]]:
    with tempfile.NamedTemporaryFile(prefix="audit_gate_", suffix=".json", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        cmd = [sys.executable, "-I", str(script), str(project), "--blind-audit", "--output", str(tmp_path)]
        if strict:
            cmd.append("--strict")
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        if tmp_path.is_file() and tmp_path.stat().st_size > 0:
            payload = json.loads(tmp_path.read_text(encoding="utf-8"))
        else:
            payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {
                "status": "fail",
                "error": proc.stderr.strip() or proc.stdout.strip(),
            }
        return proc.returncode, payload
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument(
        "--target",
        choices=("all", "lit", "exp", "rw", "survey"),
        default="all",
        help="Which stage(s) to audit in read-only blank-context mode (default: all present stages)",
    )
    parser.add_argument("--strict", action="store_true", help="Enforce strict disclosure, anti-strawman, notation, and sync gates")
    parser.add_argument("--output", help="Optional path to write combined JSON audit report")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    stages: dict[str, dict[str, object]] = {}
    overall_rc = 0
    total_errors = 0
    total_warnings = 0

    if args.target in {"all", "lit"}:
        rc_lit, rep_lit = _run_json_linter(LIT_LINT, project, strict=args.strict)
        stages["evidence-lit-review"] = rep_lit
        if rc_lit != 0 or rep_lit.get("status") != "pass":
            overall_rc = 1
        total_errors += int((rep_lit.get("summary") or {}).get("errors") or 0)
        total_warnings += int((rep_lit.get("summary") or {}).get("warnings") or 0)

    has_exp_dir = (project / "exp_plan").is_dir()
    if args.target == "exp" or (args.target == "all" and has_exp_dir):
        rc_exp, rep_exp = _run_json_linter(EXP_LINT, project, strict=args.strict)
        stages["evidence-exp-architect"] = rep_exp
        if rc_exp != 0 or rep_exp.get("status") != "pass":
            overall_rc = 1
        total_errors += int((rep_exp.get("summary") or {}).get("errors") or 0)
        total_warnings += int((rep_exp.get("summary") or {}).get("warnings") or 0)

    has_rw_dir = (project / "related_work").is_dir()
    if args.target == "rw" or (args.target == "all" and has_rw_dir):
        rc_rw, rep_rw = _run_json_linter(RW_LINT, project, strict=args.strict)
        stages["evidence-related-work"] = rep_rw
        if rc_rw != 0 or rep_rw.get("status") != "pass":
            overall_rc = 1
        total_errors += int((rep_rw.get("summary") or {}).get("errors") or 0)
        total_warnings += int((rep_rw.get("summary") or {}).get("warnings") or 0)

    has_survey_dir = (project / "survey").is_dir()
    if args.target == "survey" or (args.target == "all" and has_survey_dir):
        rc_sv, rep_sv = _run_json_linter(SURVEY_LINT, project, strict=args.strict)
        stages["evidence-survey-architect"] = rep_sv
        if rc_sv != 0 or rep_sv.get("status") != "pass":
            overall_rc = 1
        total_errors += int((rep_sv.get("summary") or {}).get("errors") or 0)
        total_warnings += int((rep_sv.get("summary") or {}).get("warnings") or 0)

    # Cross-stage SHA-256 continuity checks across lit <-> exp <-> rw <-> survey
    cross_stage_drifts: list[str] = []
    lit_hashes = (stages.get("evidence-lit-review") or {}).get("artifact_hashes") or {}
    exp_hashes = (stages.get("evidence-exp-architect") or {}).get("artifact_hashes") or {}
    exp_bound = (stages.get("evidence-exp-architect") or {}).get("upstream_bound_hashes") or {}
    rw_bound = (stages.get("evidence-related-work") or {}).get("upstream_bound_hashes") or {}
    sv_bound = (stages.get("evidence-survey-architect") or {}).get("upstream_bound_hashes") or {}

    for label, bound_map in (("lit->exp", exp_bound), ("lit->rw", rw_bound), ("lit->survey", sv_bound)):
        if isinstance(lit_hashes, dict) and isinstance(bound_map, dict):
            for fname, l_sha in lit_hashes.items():
                if fname in bound_map and bound_map[fname] != l_sha:
                    cross_stage_drifts.append(f"{label}:{fname}")
                    overall_rc = 1
                    total_errors += 1

    if isinstance(exp_hashes, dict) and isinstance(rw_bound, dict):
        for fname, e_sha in exp_hashes.items():
            if fname in rw_bound and rw_bound[fname] != e_sha:
                cross_stage_drifts.append(f"exp->rw:{fname}")
                overall_rc = 1
                total_errors += 1

    # Pairwise consistency across all active downstream gate locks on shared upstream CSVs
    downstream_bounds = [
        ("exp", exp_bound),
        ("rw", rw_bound),
        ("survey", sv_bound),
    ]
    for i in range(len(downstream_bounds)):
        for j in range(i + 1, len(downstream_bounds)):
            n_a, b_a = downstream_bounds[i]
            n_b, b_b = downstream_bounds[j]
            if isinstance(b_a, dict) and isinstance(b_b, dict) and b_a and b_b:
                for fname in set(b_a.keys()) & set(b_b.keys()):
                    if "/" not in fname and b_a[fname] != b_b[fname]:
                        drift_tag = f"{n_a}<->{n_b}:{fname}"
                        if drift_tag not in cross_stage_drifts:
                            cross_stage_drifts.append(drift_tag)
                            overall_rc = 1
                            total_errors += 1

    combined = {
        "project_dir": str(project),
        "audit_mode": "suite_blind_audit",
        "target": args.target,
        "strict": bool(args.strict),
        "status": "pass" if overall_rc == 0 else "fail",
        "summary": {
            "stages_audited": list(stages.keys()),
            "total_errors": total_errors,
            "total_warnings": total_warnings,
            "cross_stage_hash_drifts": cross_stage_drifts,
        },
        "stages": stages,
    }
    text_out = json.dumps(combined, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        out_p = Path(args.output).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text_out, encoding="utf-8")
    print(text_out, end="")
    return overall_rc


if __name__ == "__main__":
    raise SystemExit(main())
