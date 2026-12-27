#!/usr/bin/env python3
"""Verify upstream v3.x evidence bus compatibility, optionally bridge exp_plan/, and scaffold related_work/."""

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
from evidence_core.gate_lock import GateError, verify_upstream_gates  # noqa: E402

POSITIONING_COLUMNS = [
    "axis_id",
    "axis_title",
    "cars_move",
    "target_refs",
    "record_ids",
    "shared_strength",
    "structural_limitation_or_niche",
    "evidence_locators",
    "our_contrastive_wedge",
    "unused_chunk_check",
    "acknowledged_boundary",
]

STANDALONE_BRIEF_SCAFFOLD = """# Target Paper Method Brief & Positioning Scope

## 1. Target Problem & Operational Boundary
<RECORD_TARGET_PROBLEM_AND_SCOPE>

## 2. Core Method / Contribution Claims (2-3 Bullets)
<RECORD_CORE_METHOD_AND_CONTRIBUTIONS>

## 3. Explicit Non-Claims & Protocol Quarantine
<RECORD_EXPLICIT_NON_CLAIMS_AND_QUARANTINE>
"""


def default_rw_disclosure(model_or_agent: str = "") -> dict[str, object]:
    return {
        "standard": "Cochrane RAISE 2026 / PRISMA-AI",
        "model_or_agent": model_or_agent,
        "disclosure_date": date.today().isoformat(),
        "assisted_stages": [
            "reasoning_graph_construction",
            "cars_positioning_matrix",
            "unused_chunk_anti_strawman_scan",
            "dual_genre_related_work_drafting",
            "citation_and_numeric_verification",
        ],
        "scope": (
            "evidence-grounded CARS positioning, unused-chunk anti-strawman scanning, "
            "zero-orphan BibTeX subsetting, GB/T 7714-2025 formatting, and deterministic linting"
        ),
        "verification_tools_run": ["init_related_work.py"],
        "human_verification_status": "pending",
        "retention_policy": "Retain related_work/ positioning matrix, anti-strawman scan, outline lock, and .bib subset for >=5 years.",
    }


def _try_bridge_exp_plan(project: Path) -> tuple[dict[str, object] | None, str]:
    """Read locked exp_plan/ approval + chosen candidate read-only if valid."""
    approval_path = project / "exp_plan" / "gates" / "exp_gate1.approval.json"
    if not approval_path.is_file():
        return None, ""
    try:
        snap = verify_upstream_gates(project, approval_path, expected_gate_id="exp_gate1")
    except GateError:
        return None, ""

    choice = str(snap.approval.get("choice") or "").strip()
    chosen_cand: dict[str, object] = {}
    if snap.has_file("exp_plan/candidates.json"):
        raw_cands = snap.read_json_any("exp_plan/candidates.json")
        if isinstance(raw_cands, list):
            for c in raw_cands:
                if isinstance(c, dict) and str(c.get("candidate_id") or "").strip() == choice:
                    chosen_cand = c
                    break

    title = str(chosen_cand.get("title") or choice or "Locked Research Direction")
    hyp = str(chosen_cand.get("core_hypothesis") or "")
    hook = chosen_cand.get("code_or_math_anchor") if isinstance(chosen_cand.get("code_or_math_anchor"), dict) else {}
    anchors = chosen_cand.get("empirical_anchors") if isinstance(chosen_cand.get("empirical_anchors"), list) else []
    anchor_lines = [
        f"- {a.get('ref_no')} (`{a.get('record_id')}`, {a.get('locator')}): {a.get('failure_mode')}"
        for a in anchors
        if isinstance(a, dict)
    ]
    constraints = snap.approval.get("constraints") if isinstance(snap.approval.get("constraints"), dict) else {}
    brief_md = "\n".join(
        [
            "# Target Paper Method Brief & Positioning Scope (Auto-Bridged from `exp_plan/`)",
            "",
            f"- **Bridged Gate Lock**: `exp_plan/gates/exp_gate1.approval.json` (`choice = {choice}`)",
            f"- **Locked Direction Title**: {title}",
            f"- **Mechanism Class / Level**: `{chosen_cand.get('new_mechanism_class', '')}` (`{chosen_cand.get('orthogonality_level', '')}`)",
            f"- **Hardware / Schedule Envelope**: `{constraints.get('gpus', '')}`, `{constraints.get('max_days', '')}` days",
            "",
            "## 1. Core Falsifiable Positioning Hypothesis",
            hyp or "Positioning derived from locked upstream experiment blueprint.",
            "",
            "## 2. Formula-to-Code Mechanism Boundary",
            (
                f"- **Baseline Anchor**: {hook.get('baseline_ref', '')} (`{hook.get('repo_or_module', '')}`)"
                if hook
                else "- Anchored on locked upstream baselines."
            ),
            f"- **Intervention**: {hook.get('intervention', '')}" if hook else "",
            "",
            "## 3. Anchored Upstream Empirical Failure Modes",
            *(anchor_lines or ["- Inherited from verified upstream evidence_table.csv and claim_registry.csv."]),
            "",
            "## 4. Explicit Non-Claims & Protocol Quarantine",
            "- Strictly maintains four-stage zero-target protocol separation; never directly ranks target-access UDA/TTA or oracle-crop shortcuts against full-frame source-only baselines.",
            "- Paper-only Related Work compilation grounded strictly on verified upstream full-text caches; no fabricated experimental observations.",
            "",
        ]
    )
    bridge_meta = {
        "bridged": True,
        "approval_path": "exp_plan/gates/exp_gate1.approval.json",
        "locked_choice": choice,
        "locked_title": title,
        "inherited_gpus": str(constraints.get("gpus") or ""),
        "inherited_max_days": int(constraints.get("max_days") or 30),
    }
    return bridge_meta, brief_md


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Verified upstream evidence-lit-review project directory")
    parser.add_argument(
        "--mode",
        choices=("latex-paper", "zh-thesis", "both"),
        default="both",
        help="Target Related Work genre(s) (default: both)",
    )
    parser.add_argument(
        "--no-bridge-exp-plan",
        action="store_true",
        help="Do not auto-bridge exp_plan/gates/exp_gate1.approval.json even if present",
    )
    parser.add_argument("--ai-model", default="", help="AI model or agent identifier for Cochrane RAISE disclosure")
    parser.add_argument("--force", action="store_true", help="Re-initialize related_work/ scaffold if it already exists")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    ok, bus_errors = verify_bus_compatibility(project)
    if not ok:
        print(json.dumps({"project_dir": str(project), "status": "error", "errors": bus_errors}, ensure_ascii=False, indent=2))
        return 1

    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    claims = read_csv_rows(project / "claim_registry.csv")
    keep_rows = [r for r in screening if (r.get("final_decision") or "").strip() == "keep"]

    readiness_errors: list[str] = []
    if len(keep_rows) < 2:
        readiness_errors.append(f"Upstream review must have >= 2 kept studies (found {len(keep_rows)})")
    if len(evidence) < len(keep_rows):
        readiness_errors.append("Upstream evidence_table.csv has fewer rows than kept studies")
    if len(ref_map) < len(keep_rows):
        readiness_errors.append("Upstream reference_map.csv is incomplete; run sync_derived.py first")
    if not claims:
        readiness_errors.append("Upstream claim_registry.csv is empty; populate synthesis claims first")

    if readiness_errors:
        print(json.dumps({"project_dir": str(project), "status": "error", "errors": readiness_errors}, ensure_ascii=False, indent=2))
        return 1

    rw_dir = project / "related_work"
    if rw_dir.exists() and any(rw_dir.iterdir()) and not args.force:
        print(
            json.dumps(
                {
                    "project_dir": str(project),
                    "related_work_dir": str(rw_dir),
                    "status": "error",
                    "errors": ["related_work/ already exists and is non-empty (pass --force to re-scaffold)"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    (rw_dir / "gates").mkdir(parents=True, exist_ok=True)
    upstream_meta = json.loads((project / "metadata.json").read_text(encoding="utf-8"))

    bridge_meta: dict[str, object] | None = None
    brief_text = STANDALONE_BRIEF_SCAFFOLD
    if not args.no_bridge_exp_plan:
        bridge_meta, bridged_md = _try_bridge_exp_plan(project)
        if bridge_meta is not None and bridged_md:
            brief_text = bridged_md

    rw_meta: dict[str, object] = {
        "schema_version": "4.1",
        "bus_schema_version": SCHEMA_VERSION,
        "bus_schema_compat": BUS_SCHEMA_COMPAT,
        "upstream_topic": upstream_meta.get("topic", ""),
        "upstream_cutoff_date": upstream_meta.get("cutoff_date", date.today().isoformat()),
        "upstream_keep_count": len(keep_rows),
        "mode": args.mode,
        "created_date": date.today().isoformat(),
        "exp_plan_bridge": bridge_meta or {"bridged": False},
        "ai_assistance_disclosure": default_rw_disclosure(args.ai_model.strip()),
    }
    graph_scaffold = {
        "schema_version": "4.1",
        "target_method_title": str((bridge_meta or {}).get("locked_title") or ""),
        "nodes": [],
        "edges": [],
        "subsection_plan": [],
    }

    atomic_write_json(rw_dir / "rw_metadata.json", rw_meta, project_dir=project, caller="init_related_work.py")
    atomic_write_text(rw_dir / "our_method_brief.md", brief_text, project_dir=project, caller="init_related_work.py")
    atomic_write_json(rw_dir / "reasoning_graph.json", graph_scaffold, project_dir=project, caller="init_related_work.py")
    atomic_write_csv(rw_dir / "positioning_matrix.csv", POSITIONING_COLUMNS, [], project_dir=project, caller="init_related_work.py")

    print(
        json.dumps(
            {
                "project_dir": str(project),
                "related_work_dir": str(rw_dir),
                "status": "ok",
                "mode": args.mode,
                "upstream_keep_count": len(keep_rows),
                "exp_plan_bridged": bool(bridge_meta and bridge_meta.get("bridged")),
                "locked_choice": (bridge_meta or {}).get("locked_choice", ""),
                "created_files": [
                    "related_work/rw_metadata.json",
                    "related_work/our_method_brief.md",
                    "related_work/reasoning_graph.json",
                    "related_work/positioning_matrix.csv",
                    "related_work/gates/",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
