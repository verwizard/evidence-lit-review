#!/usr/bin/env python3
"""Unified single-pause SHA-256 HITL gate CLI (`survey_architecture`) for evidence-survey-architect."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from check_notation_drift import evaluate_notation_registry_and_drafts, render_notation_tex  # noqa: E402
from check_taxonomy_coverage import evaluate_taxonomy_coverage  # noqa: E402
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


def _render_architecture_review(
    *,
    dag: dict[str, object],
    tax_rep: dict[str, object],
    registry: dict[str, object],
    table_spec: dict[str, object],
) -> str:
    tax_sum = tax_rep.get("summary") or {}
    lines = [
        "# Survey Architecture, Taxonomy DAG & Notation Review (`survey_architecture`)",
        "",
        "Review the multi-axis orthogonal taxonomy DAG (100% mutually-exclusive primary coverage), unified mathematical "
        "notation ledger (`notation.tex`), and cross-page master comparison table contract below. "
        "Approving `survey_architecture` only authorizes compiling Survey prose, `longtable` LaTeX, and Word/Markdown "
        "files inside `survey/` (zero training or GPU code is executed, and upstream tables plus sibling stages remain strictly read-only).",
        "",
        f"- **Survey Title (EN)**: {dag.get('survey_title_en') or 'Structured Survey'}",
        f"- **Survey Title (ZH)**: {dag.get('survey_title_zh') or '结构化综述'}",
        f"- **Primary Taxonomy Coverage**: `{tax_sum.get('mapped_keep_studies', 0)}/{tax_sum.get('total_keep_studies', 0)}` "
        f"(`{float(tax_sum.get('primary_coverage_ratio', 0.0)) * 100:.1f}%`, residual $\\tilde{{\\rho}} = {tax_sum.get('unmapped_residual_rho_tilde', 0.0)}`)",
        f"- **Tree Depth / Leaves / Orthogonal Axes**: depth `{tax_sum.get('tree_depth', 0)}`, "
        f"`{tax_sum.get('leaf_count', 0)}` primary leaves, `{tax_sum.get('orthogonal_axes_count', 0)}` orthogonal secondary axes",
        "",
        "## 1. Primary Taxonomy DAG & Node Densities (`taxonomy_dag.json`)",
        "",
        "| Node ID | Parent | Type | Title (EN / ZH) | Count | Density $\\rho(n)$ | Assigned Studies |",
        "|---|---|---|---|---:|---:|---|",
    ]
    for nd in tax_rep.get("node_densities") or []:
        if not isinstance(nd, dict):
            continue
        ntype = "Leaf" if nd.get("is_leaf") else "Branch"
        rids = ", ".join(nd.get("record_ids") or []) if nd.get("is_leaf") else "—"
        lines.append(
            f"| `{nd.get('node_id')}` | `{nd.get('parent_id') or '—'}` | {ntype} | "
            f"{nd.get('title_en')} / {nd.get('title_zh')} | {nd.get('study_count')} | "
            f"`{nd.get('rho_density')}` | {rids} |"
        )

    orth = dag.get("orthogonal_axes") if isinstance(dag.get("orthogonal_axes"), dict) else {}
    if orth:
        lines.extend(["", "### Orthogonal Secondary Dimensions", ""])
        for ax, vals in orth.items():
            v_str = ", ".join(f"`{v}`" for v in (vals or []))
            lines.append(f"- **`{ax}`**: {v_str}")

    lines.extend(
        [
            "",
            "## 2. Unified Mathematical Notation Ledger (`notation_registry.json` -> `notation.tex`)",
            "",
            "| Macro | LaTeX Expansion | Semantic Meaning | Unit | Intro Section |",
            "|---|---|---|---|---:|",
        ]
    )
    for m in registry.get("macros") or []:
        if not isinstance(m, dict):
            continue
        lines.append(
            f"| `{m.get('macro_name')}` | ${m.get('latex_expansion')}$ | {m.get('semantic_meaning')} | "
            f"`{m.get('domain_unit') or '—'}` | {m.get('introduced_in_section', 1)} |"
        )

    mappings = registry.get("paper_symbol_mappings") or []
    if mappings:
        lines.extend(["", "### Cross-Paper Symbol Harmonization", ""])
        for mp in mappings:
            if isinstance(mp, dict):
                lines.append(
                    f"- **`{mp.get('record_id')}`**: `{mp.get('source_symbol')}` -> `{mp.get('unified_macro')}` ({mp.get('note')})"
                )

    lines.extend(
        [
            "",
            "## 3. Cross-Page Master `longtable` Contract (`master_table_spec.json`)",
            "",
            f"- **Caption (EN)**: {table_spec.get('table_title_en')}",
            f"- **Caption (ZH)**: {table_spec.get('table_title_zh')}",
            "",
            "| Column Key | Header (EN) | Header (ZH) | Width (`\\textwidth`) |",
            "|---|---|---|---:|",
        ]
    )
    for col in table_spec.get("columns") or []:
        if isinstance(col, dict):
            lines.append(
                f"| `{col.get('key')}` | {col.get('header_en')} | {col.get('header_zh')} | `{col.get('width_textwidth')}` |"
            )

    lines.extend(
        [
            "",
            "## 4. Researcher Confirmation",
            "",
            "Reply in the next turn (after at least 15 seconds) confirming approval with a custom non-generic phrase (not `ok`/`yes`) and a brief architecture rationale. "
            'Example: `"APPROVE_ARCHITECTURE | Phrase: SURVEY-DAG-LOCK-1230 | Approved 100%-coverage taxonomy, notation ledger, and longtable columns"` '
            "(maps to `--choice APPROVE_ARCHITECTURE`, `--confirm-phrase`, `--human-note`).",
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
    parser.add_argument("--gate", choices=("survey_architecture",), default="survey_architecture")
    parser.add_argument("--choice", default="APPROVE_ARCHITECTURE", help="Approval choice (default: APPROVE_ARCHITECTURE)")
    parser.add_argument("--confirm-phrase", default="", help="Researcher-chosen non-generic confirmation phrase")
    parser.add_argument("--gpus", default="", help="Execution boundary (defaults to 'writing-only (no GPU execution)')")
    parser.add_argument("--max-days", type=int, default=0, help="Writing schedule bound in days (default: 45)")
    parser.add_argument("--human-note", default="", help="Researcher decision rationale and taxonomy/notation note (>=15 chars)")
    parser.add_argument("--reviewer", default="human_researcher", help="Reviewer identifier")
    parser.add_argument("--strict-tty", action="store_true", help="Require direct interactive TTY terminal execution")
    parser.add_argument("--cooldown-sec", type=float, default=DEFAULT_COOLDOWN_SEC, help="Minimum seconds between prepare and approve")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    survey_dir = project / "survey"
    approval_path = survey_dir / "gates" / f"{args.gate}.approval.json"
    meta_path = survey_dir / "survey_metadata.json"

    try:
        if args.action == "prepare":
            dag_path = survey_dir / "taxonomy_dag.json"
            map_path = survey_dir / "paper_taxonomy_map.csv"
            reg_path = survey_dir / "notation_registry.json"
            spec_path = survey_dir / "master_table_spec.json"
            for req in (dag_path, map_path, reg_path, spec_path):
                if not req.is_file():
                    raise GateError(f"Missing required pre-gate file: {req.relative_to(project)}", exit_code=2)

            dag = json.loads(dag_path.read_text(encoding="utf-8"))
            map_rows = read_csv_rows(map_path)
            screening = read_csv_rows(project / "screening.csv")
            tax_rep = evaluate_taxonomy_coverage(dag=dag, map_rows=map_rows, screening_rows=screening)
            tax_rep["project_dir"] = str(project)
            atomic_write_json(survey_dir / "taxonomy_coverage_report.json", tax_rep, project_dir=project, caller="gate.py:prepare")
            if tax_rep["summary"]["errors"] > 0:
                raise GateError(f"Taxonomy coverage failed pre-gate validation: {tax_rep['errors']}", exit_code=2)

            registry = json.loads(reg_path.read_text(encoding="utf-8"))
            not_rep = evaluate_notation_registry_and_drafts(registry=registry, scan_drafts=False)
            not_rep["project_dir"] = str(project)
            atomic_write_json(survey_dir / "notation_drift_report.json", not_rep, project_dir=project, caller="gate.py:prepare")
            if not_rep["summary"]["errors"] > 0:
                raise GateError(f"Notation registry failed pre-gate validation: {not_rep['errors']}", exit_code=2)

            atomic_write_text(
                survey_dir / "notation.tex",
                render_notation_tex(registry),
                encoding="utf-8",
                project_dir=project,
                caller="gate.py:prepare",
            )

            table_spec = json.loads(spec_path.read_text(encoding="utf-8"))
            cols = table_spec.get("columns") if isinstance(table_spec.get("columns"), list) else []
            if len(cols) < 3:
                raise GateError("survey/master_table_spec.json must declare >= 3 columns", exit_code=2)

            review_md = _render_architecture_review(
                dag=dag,
                tax_rep=tax_rep,
                registry=registry,
                table_spec=table_spec,
            )
            atomic_write_text(survey_dir / "gate_architecture_review.md", review_md, project_dir=project, caller="gate.py:prepare")

            stage_rels = [
                "survey/taxonomy_dag.json",
                "survey/paper_taxonomy_map.csv",
                "survey/notation_registry.json",
                "survey/notation.tex",
                "survey/master_table_spec.json",
                "survey/gate_architecture_review.md",
            ]
            prep = prepare_gate(
                project,
                gate_id=args.gate,
                candidate_ids=["APPROVE_ARCHITECTURE", "REVISE_ARCHITECTURE"],
                stage_rel_paths=stage_rels,
                review_doc_rel_path="survey/gate_architecture_review.md",
            )
            record_verification_tool(meta_path, "gate.py:prepare")
            print(
                json.dumps(
                    {
                        "status": "prepared_awaiting_human",
                        "gate": args.gate,
                        "prepared_at": prep["prepared_at"],
                        "candidate_ids": prep["candidate_ids"],
                        "review_doc": prep["review_doc"],
                        "bound_files_count": len(prep["bound_artifacts"]),
                        "primary_coverage_ratio": tax_rep["summary"]["primary_coverage_ratio"],
                        "macros_locked": not_rep["summary"]["macros_registered"],
                        "next_step": "PAUSE NOW. Wait for researcher confirmation phrase and architecture approval note in the next turn.",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.action == "approve":
            eff_gpus = args.gpus.strip() or "writing-only (no GPU execution)"
            eff_days = args.max_days if args.max_days > 0 else 45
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
            record_verification_tool(meta_path, f"gate.py:approve:{args.gate}")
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
