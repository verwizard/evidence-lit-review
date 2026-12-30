#!/usr/bin/env python3
"""Cryptographic HITL outline gate CLI for evidence-related-work with pre-gate Unused-Chunk Anti-Strawman scan."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_json,
    atomic_write_text,
    read_csv_rows,
)
from evidence_core.bus_schema import record_verification_tool  # noqa: E402
from evidence_core.gate_lock import (  # noqa: E402
    DEFAULT_COOLDOWN_SEC,
    GateError,
    approve_gate,
    prepare_gate,
    verify_upstream_gates,
)
from related_work_lint import run_unused_chunk_scan  # noqa: E402

UNEDITED_MARKER_RE = re.compile(r"<RECORD_[A-Z0-9_]+>")


def _render_outline_brief(
    *,
    graph: dict[str, object],
    pos_rows: list[dict[str, str]],
    scan_rep: dict[str, object],
    bridge_meta: dict[str, object],
) -> str:
    lines = [
        "# Related Work Outline & Anti-Strawman Review (`rw_outline`)",
        "",
        "Review the CARS thematic axes, positioning contrasts, and pre-gate Unused-Chunk Anti-Strawman scan below. "
        "Approving `rw_outline` only authorizes compiling Related Work text and bibliography files inside `related_work/` "
        "(no training or GPU code is executed, and upstream tables plus `exp_plan/` remain strictly read-only).",
        "",
    ]
    if bridge_meta.get("bridged"):
        lines.append(
            f"- **Auto-Bridged Experiment Lock**: `{bridge_meta.get('approval_path')}` "
            f"(`choice = {bridge_meta.get('locked_choice')}`: {bridge_meta.get('locked_title')})"
        )
    lines.append(f"- **Target Method / Scope**: {graph.get('target_method_title') or 'See our_method_brief.md'}")
    scan_sum = scan_rep.get("summary") or {}
    row_bounded_n = sum(1 for r in pos_rows if str(r.get("unused_chunk_check") or "").strip() == "verified_bounded")
    lines.append(
        f"- **Pre-Gate Unused-Chunk Anti-Strawman Scan**: scanned `{scan_sum.get('record_cache_pairs_scanned', 0)}` full-text pairs -> "
        f"`{scan_sum.get('unacknowledged_contradiction_risks', 0)}` unacknowledged risks, "
        f"`{row_bounded_n}` verified-bounded matrix row(s) (`{scan_sum.get('resolved_bounded', 0)}` flagged uncited passage(s) explicitly bounded)."
    )
    sub_plan = graph.get("subsection_plan") if isinstance(graph.get("subsection_plan"), list) else []
    if sub_plan:
        sub_titles = [
            f"`{sp.get('axis_id', '')}` {sp.get('title_en') or sp.get('title_zh') or ''}".strip()
            for sp in sub_plan
            if isinstance(sp, dict)
        ]
        if sub_titles:
            lines.append("- **Planned Subsections (`reasoning_graph.json`)**: " + "; ".join(sub_titles))
    lines.extend(
        [
            "",
            "## 1. CARS Positioning Axes (`positioning_matrix.csv`)",
            "",
            "| Axis | Move | Refs | Structural Limitation / Niche | Our Contrastive Wedge | Anti-Strawman Check |",
            "|---|---|---|---|---|---|",
        ]
    )
    for row in pos_rows:
        lines.append(
            f"| **{row.get('axis_id', '')}**: {row.get('axis_title', '')} | `{row.get('cars_move', '')}` | "
            f"{row.get('target_refs', '')} | {row.get('structural_limitation_or_niche', '')} | "
            f"{row.get('our_contrastive_wedge', '')} | `{row.get('unused_chunk_check', '')}` |"
        )

    lines.extend(["", "## 2. Pre-Gate Unused-Chunk Anti-Strawman Findings", ""])
    findings = scan_rep.get("findings") or []
    if not findings:
        lines.append("No uncited high-overlap contradiction passages detected across cached full texts.")
    else:
        for f in findings:
            lines.append(
                f"- **{f.get('axis_id')} / `{f.get('record_id')}`** (`{f.get('resolution_status')}`, overlap=`{f.get('concept_overlap')}`): "
                f"uncited section *{f.get('uncited_section_heading')}* in `{f.get('cache_file')}` "
                f"(terms: `{', '.join(f.get('matched_concepts') or [])}`)."
                + (f" Bounded note: {f.get('acknowledged_boundary')}" if f.get("acknowledged_boundary") else "")
            )

    lines.extend(
        [
            "",
            "## 3. Researcher Confirmation",
            "",
            "Reply in the next turn (after at least 15 seconds) confirming approval with a custom non-generic phrase (not `ok`/`yes`) and a brief outline note. "
            'Example: `"APPROVE_OUTLINE | Phrase: RW-CARS-LOCK-1230 | Approved four-axis CARS outline and bounded nuances"` '
            "(maps to `--choice APPROVE_OUTLINE`, `--confirm-phrase`, `--human-note`).",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--action", choices=("prepare", "approve", "verify", "status"), required=True)
    parser.add_argument("--gate", choices=("rw_outline",), default="rw_outline")
    parser.add_argument("--choice", default="APPROVE_OUTLINE", help="Approval choice (default: APPROVE_OUTLINE)")
    parser.add_argument("--confirm-phrase", default="", help="Researcher-chosen non-generic confirmation phrase")
    parser.add_argument("--gpus", default="", help="Hardware/execution boundary (defaults to inherited exp_plan or 'writing-only')")
    parser.add_argument("--max-days", type=int, default=0, help="Writing/revision schedule bound in days (default: inherited or 30)")
    parser.add_argument("--human-note", default="", help="Researcher decision rationale and outline boundary note (>=15 chars)")
    parser.add_argument("--reviewer", default="human_researcher", help="Reviewer identifier")
    parser.add_argument("--strict-tty", action="store_true", help="Require direct interactive TTY terminal execution")
    parser.add_argument("--cooldown-sec", type=float, default=DEFAULT_COOLDOWN_SEC, help="Minimum seconds between prepare and approve")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    rw_dir = project / "related_work"
    approval_path = rw_dir / "gates" / f"{args.gate}.approval.json"
    rw_meta_path = rw_dir / "rw_metadata.json"
    rw_meta = json.loads(rw_meta_path.read_text(encoding="utf-8")) if rw_meta_path.is_file() else {}
    bridge_meta = rw_meta.get("exp_plan_bridge") if isinstance(rw_meta.get("exp_plan_bridge"), dict) else {}

    try:
        if args.action == "prepare":
            brief_path = rw_dir / "our_method_brief.md"
            graph_path = rw_dir / "reasoning_graph.json"
            pos_path = rw_dir / "positioning_matrix.csv"
            for req in (brief_path, graph_path, pos_path):
                if not req.is_file():
                    raise GateError(f"Missing required pre-gate file: {req.relative_to(project)}", exit_code=2)
            brief_text = brief_path.read_text(encoding="utf-8")
            if UNEDITED_MARKER_RE.search(brief_text):
                raise GateError("related_work/our_method_brief.md still contains unedited <RECORD_...> markers", exit_code=2)
            graph = json.loads(graph_path.read_text(encoding="utf-8"))
            if not isinstance(graph, dict) or len(graph.get("nodes") or []) < 3 or len(graph.get("subsection_plan") or []) < 2:
                raise GateError("related_work/reasoning_graph.json must define >= 3 nodes and >= 2 subsection_plan axes", exit_code=2)
            pos_rows = read_csv_rows(pos_path)
            if len(pos_rows) < 2:
                raise GateError("related_work/positioning_matrix.csv must contain >= 2 rows before Gate preparation", exit_code=2)

            # Run pre-gate Unused-Chunk Anti-Strawman Scan and write report
            scan_rep = run_unused_chunk_scan(project, pos_rows)
            atomic_write_json(rw_dir / "unused_chunk_scan_report.json", scan_rep, project_dir=project, caller="gate.py:prepare")

            outline_md = _render_outline_brief(
                graph=graph,
                pos_rows=pos_rows,
                scan_rep=scan_rep,
                bridge_meta=bridge_meta,
            )
            atomic_write_text(rw_dir / "gate_outline_review.md", outline_md, project_dir=project, caller="gate.py:prepare")

            stage_rels = [
                "related_work/our_method_brief.md",
                "related_work/reasoning_graph.json",
                "related_work/positioning_matrix.csv",
                "related_work/unused_chunk_scan_report.json",
                "related_work/gate_outline_review.md",
            ]
            if bridge_meta.get("bridged") and (project / "exp_plan" / "gates" / "exp_gate1.approval.json").is_file():
                stage_rels.append("exp_plan/gates/exp_gate1.approval.json")

            prep = prepare_gate(
                project,
                gate_id=args.gate,
                candidate_ids=["APPROVE_OUTLINE", "REVISE_OUTLINE"],
                stage_rel_paths=stage_rels,
                review_doc_rel_path="related_work/gate_outline_review.md",
            )
            record_verification_tool(rw_meta_path, "gate.py:prepare")
            print(
                json.dumps(
                    {
                        "status": "prepared_awaiting_human",
                        "gate": args.gate,
                        "prepared_at": prep["prepared_at"],
                        "candidate_ids": prep["candidate_ids"],
                        "review_doc": prep["review_doc"],
                        "bound_files_count": len(prep["bound_artifacts"]),
                        "anti_strawman_unacknowledged": scan_rep["summary"]["unacknowledged_contradiction_risks"],
                        "next_step": "PAUSE NOW. Wait for researcher confirmation phrase and outline approval note in the next turn.",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.action == "approve":
            eff_gpus = args.gpus.strip() or str(bridge_meta.get("inherited_gpus") or "writing-only (no GPU execution)")
            eff_days = args.max_days if args.max_days > 0 else int(bridge_meta.get("inherited_max_days") or 30)
            approved = approve_gate(
                project,
                gate_id=args.gate,
                approval_path=approval_path,
                choice=args.choice,
                confirm_phrase=args.confirm_phrase,
                gpus=eff_gpus,
                max_days=eff_days,
                human_note=args.human_note,
                reviewer=args.reviewer,
                strict_tty=args.strict_tty,
                cooldown_sec=args.cooldown_sec,
            )
            record_verification_tool(rw_meta_path, f"gate.py:approve:{args.gate}")
            print(
                json.dumps(
                    {
                        "status": "approved",
                        "gate": args.gate,
                        "choice": approved["choice"],
                        "approval_channel": approved["approval_channel"],
                        "elapsed_sec": approved["elapsed_sec"],
                        "approval_file": str(approval_path),
                        "bound_files_count": len(approved["bound_artifacts"]),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.action == "verify":
            snap = verify_upstream_gates(
                project,
                approval_path,
                expected_gate_id=args.gate,
                min_cooldown_sec=args.cooldown_sec,
            )
            print(
                json.dumps(
                    {
                        "status": "verified",
                        "gate": snap.gate_id,
                        "choice": snap.approval.get("choice"),
                        "approval_channel": snap.approval.get("approval_channel"),
                        "verified_files_count": len(snap.sha256_by_rel),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        prep_file = project / ".evidence_state" / f"gate_prep_{args.gate}.json"
        print(
            json.dumps(
                {
                    "gate": args.gate,
                    "prepared": prep_file.is_file(),
                    "approved": approval_path.is_file(),
                    "approval_path": str(approval_path) if approval_path.is_file() else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except GateError as exc:
        print(
            json.dumps(
                {
                    "status": "gate_blocked",
                    "gate": args.gate,
                    "action": args.action,
                    "error": str(exc),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
