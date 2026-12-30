#!/usr/bin/env python3
"""Initialize survey/ downstream workspace from a verified v3.x 10-table evidence bus (100% read-only upstream)."""

from __future__ import annotations

import argparse
import json
import re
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
    read_csv_rows,
)
from evidence_core.bibtex_utils import make_cite_key  # noqa: E402
from evidence_core.bus_schema import default_ai_disclosure, verify_bus_compatibility  # noqa: E402

TAXONOMY_MAP_COLUMNS = [
    "record_id",
    "ref_no",
    "cite_key",
    "primary_leaf_id",
    "secondary_tags",
    "paradigm_era",
    "core_operator",
    "evaluation_regime",
    "key_limitation_tag",
]


def _cell(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


def _humanize_route(route_key: str) -> str:
    words = [w for w in re.split(r"[_\-\s]+", route_key.strip()) if w]
    return " ".join(w.upper() if w.lower() in {"dg", "uda", "tta", "odr", "pnp", "rag", "vla", "slam"} else w.capitalize() for w in words) or "General Paradigm"


def _short_clause(text: str, max_len: int = 88) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    if not s:
        return "Unspecified"
    first = re.split(r"[;；。]", s)[0].strip()
    if len(first) <= max_len:
        return first
    return first[: max_len - 3].rstrip() + "..."


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument(
        "--mode",
        choices=("latex-survey", "zh-survey", "both"),
        default="both",
        help="Target Survey deliverable mode (default: both)",
    )
    parser.add_argument("--ai-model", default="", help="Model/agent identifier for Cochrane RAISE / PRISMA-AI disclosure")
    parser.add_argument("--force", action="store_true", help="Re-initialize starter templates inside survey/ if already present")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    ok, bus_errs = verify_bus_compatibility(project)
    if not ok:
        print(json.dumps({"status": "error", "errors": bus_errs}, ensure_ascii=False, indent=2))
        return 1
    upstream_meta = json.loads((project / "metadata.json").read_text(encoding="utf-8")) if (project / "metadata.json").is_file() else {}

    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    routes = read_csv_rows(project / "evidence_matrix_by_route.csv")

    keep_rows = [r for r in screening if _cell(r, "final_decision") == "keep" and _cell(r, "record_id")]
    if not keep_rows or not evidence:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "Upstream project must contain at least 1 kept study in screening.csv and extracted rows in evidence_table.csv",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    survey_dir = project / "survey"
    gates_dir = survey_dir / "gates"
    gates_dir.mkdir(parents=True, exist_ok=True)

    meta_path = survey_dir / "survey_metadata.json"
    dag_path = survey_dir / "taxonomy_dag.json"
    map_path = survey_dir / "paper_taxonomy_map.csv"
    reg_path = survey_dir / "notation_registry.json"
    spec_path = survey_dir / "master_table_spec.json"

    if meta_path.is_file() and not args.force:
        print(
            json.dumps(
                {
                    "status": "already_initialized",
                    "project_dir": str(project),
                    "survey_dir": str(survey_dir),
                    "message": "survey/ already exists; pass --force to overwrite starter templates.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    ev_by_id = {_cell(r, "record_id"): r for r in evidence if _cell(r, "record_id")}
    rm_by_id = {_cell(r, "record_id"): r for r in ref_map if _cell(r, "record_id")}

    # Discover distinct technical routes in canonical order
    ordered_routes: list[str] = []
    seen_rt: set[str] = set()
    for r in [*routes, *evidence]:
        rt = _cell(r, "technical_route")
        if rt and rt not in seen_rt:
            seen_rt.add(rt)
            ordered_routes.append(rt)
    if not ordered_routes:
        ordered_routes = ["core_methodology"]

    # Build 2-level rooted primary taxonomy DAG
    nodes: list[dict[str, str]] = [
        {"id": "ROOT", "parent_id": "", "title_en": "Included Corpus", "title_zh": "全部纳入文献"},
        {"id": "B01", "parent_id": "ROOT", "title_en": "Core Methodological Branches", "title_zh": "核心技术路线分支"},
    ]
    leaf_by_route: dict[str, str] = {}
    for idx, rt in enumerate(ordered_routes, start=1):
        lid = f"L{idx:02d}"
        leaf_by_route[rt] = lid
        human_title = _humanize_route(rt)
        nodes.append(
            {
                "id": lid,
                "parent_id": "B01",
                "route_key": rt,
                "title_en": human_title,
                "title_zh": human_title,
            }
        )

    topic = str(upstream_meta.get("topic") or "Systematic Domain Survey")
    dag_payload = {
        "schema_version": "4.2",
        "survey_title_en": f"Structured Evidence Survey: {topic}",
        "survey_title_zh": f"结构化证据综述：{topic}",
        "primary_axis": {
            "axis_id": "primary_paradigm",
            "title_en": "Primary Methodological Paradigm",
            "title_zh": "核心方法论范式",
            "root_id": "ROOT",
            "nodes": nodes,
        },
        "orthogonal_axes": {
            "comparison_regime": ["comparable", "partially_comparable", "not_comparable"],
            "evidence_tier": ["strong_high", "strong_moderate", "strong_low", "partial_evidence"],
        },
    }

    # Build 100%-coverage paper_taxonomy_map.csv rows
    used_keys: set[str] = set()
    map_rows: list[dict[str, str]] = []
    default_leaf = f"L{1:02d}"
    for idx, kr in enumerate(keep_rows, start=1):
        rid = _cell(kr, "record_id")
        ev = ev_by_id.get(rid, {})
        rm = rm_by_id.get(rid, {})
        ref_no = _cell(rm, "ref_no") or _cell(ev, "ref_no") or f"[{idx}]"
        ckey = make_cite_key(rm if _cell(rm, "cite_key") else kr, used_keys)
        rt = _cell(ev, "technical_route")
        leaf_id = leaf_by_route.get(rt, default_leaf)

        comp_val = _cell(ev, "comparison_validity") or "partially_comparable"
        if comp_val not in {"comparable", "partially_comparable", "not_comparable"}:
            comp_val = "partially_comparable"
        strength = _cell(ev, "evidence_strength") or "strong"
        mqual = _cell(ev, "methodological_quality") or "moderate"
        ev_tier = "partial_evidence" if strength == "partial" else f"strong_{mqual if mqual in {'high', 'moderate', 'low'} else 'moderate'}"

        yr = _cell(kr, "year") or "n.d."
        stype = _cell(ev, "study_type") or _cell(kr, "document_type") or "empirical"
        map_rows.append(
            {
                "record_id": rid,
                "ref_no": ref_no,
                "cite_key": ckey,
                "primary_leaf_id": leaf_id,
                "secondary_tags": f"comparison_regime={comp_val}; evidence_tier={ev_tier}",
                "paradigm_era": f"{yr} ({stype})",
                "core_operator": _short_clause(_cell(ev, "method"), 84),
                "evaluation_regime": _short_clause(_cell(ev, "datasets"), 76),
                "key_limitation_tag": _short_clause(_cell(ev, "limitations"), 84),
            }
        )

    notation_payload = {
        "schema_version": "4.2",
        "macros": [
            {
                "macro_name": "\\NodeDensity",
                "latex_expansion": "\\rho",
                "semantic_meaning": "Taxonomy node coverage density over included studies",
                "domain_unit": "[0, 1]",
                "introduced_in_section": 1,
            }
        ],
        "paper_symbol_mappings": [],
        "acronyms": [],
        "forbidden_raw_patterns": [],
    }

    table_spec_payload = {
        "schema_version": "4.2",
        "table_title_en": "Comprehensive Multi-Axis Comparison of All Included Studies",
        "table_title_zh": "纳入研究多维正交分类与方法对比总表",
        "label": "tab:survey_master_comparison",
        "columns": [
            {"key": "study_ref", "header_en": "Study", "header_zh": "研究文献", "width_textwidth": 0.14},
            {"key": "primary_leaf", "header_en": "Taxonomy Leaf", "header_zh": "主分类叶节点", "width_textwidth": 0.13},
            {"key": "paradigm_era", "header_en": "Year & Type", "header_zh": "年份与类型", "width_textwidth": 0.11},
            {"key": "core_operator", "header_en": "Core Mechanism", "header_zh": "核心机制与算子", "width_textwidth": 0.18},
            {"key": "evaluation_regime", "header_en": "Evaluation Setup", "header_zh": "评测数据集与协议", "width_textwidth": 0.14},
            {"key": "key_limitation_tag", "header_en": "Structural Boundary", "header_zh": "关键局限与边界", "width_textwidth": 0.16},
        ],
    }

    disclosure = default_ai_disclosure(args.ai_model)
    disclosure["scope_used"] = [
        "multi_axis_taxonomy_dag_construction",
        "discourse_notation_ledger_alignment",
        "cross_page_master_table_compilation",
        "dual_genre_survey_synthesis",
    ]
    survey_meta = {
        "skill": "evidence-survey-architect",
        "skill_version": "4.2.0",
        "bus_schema_version": str(upstream_meta.get("schema_version") or "3.0"),
        "created_date": date.today().isoformat(),
        "mode": args.mode,
        "keep_studies_count": len(keep_rows),
        "primary_leaves_seeded": len(leaf_by_route),
        "ai_assistance_disclosure": disclosure,
    }

    atomic_write_json(meta_path, survey_meta, project_dir=project, caller="init_survey.py")
    atomic_write_json(dag_path, dag_payload, project_dir=project, caller="init_survey.py")
    atomic_write_csv(map_path, TAXONOMY_MAP_COLUMNS, map_rows, project_dir=project, caller="init_survey.py")
    atomic_write_json(reg_path, notation_payload, project_dir=project, caller="init_survey.py")
    atomic_write_json(spec_path, table_spec_payload, project_dir=project, caller="init_survey.py")

    print(
        json.dumps(
            {
                "status": "initialized",
                "project_dir": str(project),
                "survey_dir": str(survey_dir),
                "mode": args.mode,
                "keep_studies_count": len(keep_rows),
                "primary_leaves_seeded": len(leaf_by_route),
                "files_created": [
                    "survey/survey_metadata.json",
                    "survey/taxonomy_dag.json",
                    "survey/paper_taxonomy_map.csv",
                    "survey/notation_registry.json",
                    "survey/master_table_spec.json",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
