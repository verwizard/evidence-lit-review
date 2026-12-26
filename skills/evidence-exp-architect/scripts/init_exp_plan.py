#!/usr/bin/env python3
"""Verify upstream v3.x evidence bus compatibility and scaffold exp_plan/ without mutating upstream files."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_csv,
    atomic_write_json,
    atomic_write_text,
    read_csv_rows,
)
from evidence_core.bus_schema import (  # noqa: E402
    BUS_SCHEMA_COMPAT,
    SCHEMA_VERSION,
    verify_bus_compatibility,
)

ABLATION_COLUMNS = [
    "ablation_id",
    "component_or_factor",
    "variant_name",
    "hypothesis_tested",
    "held_constant",
    "primary_metric",
    "expected_direction",
    "log_source_path",
    "log_sha256",
    "observed_value",
    "human_closed",
    "notes",
]

HUMAN_PRIOR_SCAFFOLD = """# Researcher Prior, Intuition & Compute Envelope

## 1. Domain Intuition & Suspected Failure Mechanism
<RECORD_RESEARCHER_DOMAIN_INTUITION>

## 2. Closed or Paused Prior Routes (Do Not Resurrect)
<RECORD_CLOSED_OR_PAUSED_ROUTES>

## 3. Hardware, GPU-Hour & Schedule Envelope
<RECORD_HARDWARE_AND_SCHEDULE_BOUNDS>

## 4. Target Evaluation & Leakage Boundary
<RECORD_EVALUATION_AND_TARGET_ACCESS_BOUNDARY>
"""


def default_exp_disclosure(model_or_agent: str = "") -> dict[str, object]:
    return {
        "standard": "Cochrane RAISE 2026 / PRISMA-AI",
        "model_or_agent": model_or_agent,
        "disclosure_date": date.today().isoformat(),
        "assisted_stages": [
            "hypothesis_generation",
            "dual_window_novelty_audit",
            "mve_preregistration",
            "ablation_planning",
            "blueprint_drafting",
        ],
        "scope": (
            "evidence-anchored hypothesis formulation, ClaimNov dual-window anti-scoop probing, "
            "48h MVE preregistration, and deterministic protocol verification"
        ),
        "verification_tools_run": ["init_exp_plan.py"],
        "human_verification_status": "pending",
        "retention_policy": "Retain exp_plan/ candidates, novelty_audit.json, approval locks, and run logs for >=5 years.",
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Verified upstream evidence-lit-review project directory")
    parser.add_argument(
        "--mode",
        choices=("latex-paper", "zh-thesis", "both"),
        default="both",
        help="Target experiment plan genre(s) (default: both)",
    )
    parser.add_argument("--ai-model", default="", help="AI model or agent identifier for Cochrane RAISE disclosure")
    parser.add_argument("--force", action="store_true", help="Re-initialize exp_plan/ scaffold if it already exists")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    ok, bus_errors = verify_bus_compatibility(project)
    if not ok:
        print(
            json.dumps(
                {
                    "project_dir": str(project),
                    "status": "error",
                    "errors": bus_errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    comparisons = read_csv_rows(project / "comparison_matrix.csv")
    conflicts = read_csv_rows(project / "conflict_matrix.csv")
    claims = read_csv_rows(project / "claim_registry.csv")
    keep_rows = [r for r in screening if (r.get("final_decision") or "").strip() == "keep"]

    readiness_errors: list[str] = []
    if len(keep_rows) < 2:
        readiness_errors.append(f"Upstream review must have >= 2 kept studies (found {len(keep_rows)})")
    if len(evidence) < len(keep_rows):
        readiness_errors.append("Upstream evidence_table.csv has fewer rows than kept studies")
    if not comparisons:
        readiness_errors.append("Upstream comparison_matrix.csv is empty; populate protocol comparisons first")
    if not conflicts:
        readiness_errors.append("Upstream conflict_matrix.csv is empty; populate heterogeneity/conflicts first")
    if not claims:
        readiness_errors.append("Upstream claim_registry.csv is empty; register upstream synthesis claims first")

    if readiness_errors:
        print(
            json.dumps(
                {
                    "project_dir": str(project),
                    "status": "error",
                    "errors": readiness_errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    exp_dir = project / "exp_plan"
    if exp_dir.exists() and any(exp_dir.iterdir()) and not args.force:
        print(
            json.dumps(
                {
                    "project_dir": str(project),
                    "exp_plan_dir": str(exp_dir),
                    "status": "error",
                    "errors": ["exp_plan/ already exists and is non-empty (pass --force to re-scaffold)"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    (exp_dir / "gates").mkdir(parents=True, exist_ok=True)
    upstream_meta = json.loads((project / "metadata.json").read_text(encoding="utf-8"))

    exp_meta = {
        "schema_version": "4.0",
        "bus_schema_version": SCHEMA_VERSION,
        "bus_schema_compat": BUS_SCHEMA_COMPAT,
        "upstream_topic": upstream_meta.get("topic", ""),
        "upstream_cutoff_date": upstream_meta.get("cutoff_date", date.today().isoformat()),
        "upstream_keep_count": len(keep_rows),
        "mode": args.mode,
        "created_date": date.today().isoformat(),
        "ai_assistance_disclosure": default_exp_disclosure(args.ai_model.strip()),
    }
    atomic_write_json(exp_dir / "exp_metadata.json", exp_meta, project_dir=project, caller="init_exp_plan.py")
    atomic_write_text(exp_dir / "human_prior.md", HUMAN_PRIOR_SCAFFOLD, project_dir=project, caller="init_exp_plan.py")
    atomic_write_json(exp_dir / "candidates.json", [], project_dir=project, caller="init_exp_plan.py")
    atomic_write_csv(exp_dir / "ablation_matrix.csv", ABLATION_COLUMNS, [], project_dir=project, caller="init_exp_plan.py")

    print(
        json.dumps(
            {
                "project_dir": str(project),
                "exp_plan_dir": str(exp_dir),
                "status": "ok",
                "mode": args.mode,
                "upstream_keep_count": len(keep_rows),
                "created_files": [
                    "exp_plan/exp_metadata.json",
                    "exp_plan/human_prior.md",
                    "exp_plan/candidates.json",
                    "exp_plan/ablation_matrix.csv",
                    "exp_plan/gates/",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
