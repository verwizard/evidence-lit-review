#!/usr/bin/env python3
"""TaxoAdapt-style multi-axis orthogonal taxonomy DAG validator enforcing 100% mutually-exclusive keep-study coverage."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import atomic_write_json, read_csv_rows  # noqa: E402
from evidence_core.bus_schema import record_verification_tool  # noqa: E402

REQUIRED_MAP_COLUMNS = (
    "record_id",
    "ref_no",
    "cite_key",
    "primary_leaf_id",
    "secondary_tags",
    "paradigm_era",
    "core_operator",
    "evaluation_regime",
    "key_limitation_tag",
)


def _cell(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


def evaluate_taxonomy_coverage(
    *,
    dag: dict[str, object],
    map_rows: list[dict[str, str]],
    screening_rows: list[dict[str, str]],
    min_leaf_size: int = 1,
    max_leaf_share: float = 0.60,
) -> dict[str, object]:
    errors: list[str] = []
    warnings: list[str] = []

    keep_ids = [_cell(r, "record_id") for r in screening_rows if _cell(r, "final_decision") == "keep" and _cell(r, "record_id")]
    keep_set = set(keep_ids)
    total_keep = len(keep_ids)
    if total_keep == 0:
        errors.append("Upstream screening.csv contains 0 kept studies")

    primary = dag.get("primary_axis") if isinstance(dag.get("primary_axis"), dict) else {}
    root_id = str(primary.get("root_id") or "ROOT").strip()
    raw_nodes = primary.get("nodes") if isinstance(primary.get("nodes"), list) else []

    nodes_by_id: dict[str, dict[str, str]] = {}
    children_by_id: dict[str, list[str]] = {}
    for item in raw_nodes:
        if not isinstance(item, dict):
            continue
        nid = str(item.get("id") or "").strip()
        pid = str(item.get("parent_id") or "").strip()
        if not nid:
            errors.append("Taxonomy node with empty 'id' in primary_axis.nodes")
            continue
        if nid in nodes_by_id:
            errors.append(f"Duplicate taxonomy node id '{nid}' in primary_axis.nodes")
            continue
        nodes_by_id[nid] = {
            "id": nid,
            "parent_id": pid,
            "title_en": str(item.get("title_en") or nid).strip(),
            "title_zh": str(item.get("title_zh") or item.get("title_en") or nid).strip(),
        }
        children_by_id.setdefault(nid, [])

    if root_id not in nodes_by_id:
        errors.append(f"Root node '{root_id}' missing from primary_axis.nodes")

    for nid, nd in nodes_by_id.items():
        pid = nd["parent_id"]
        if nid == root_id:
            if pid:
                errors.append(f"Root node '{root_id}' must have empty parent_id (got '{pid}')")
            continue
        if not pid or pid not in nodes_by_id:
            errors.append(f"Taxonomy node '{nid}' references missing parent_id '{pid}'")
        else:
            children_by_id.setdefault(pid, []).append(nid)

    # Cycle & root-reachability check
    max_depth = 0
    for nid in nodes_by_id:
        seen_chain: list[str] = []
        cur = nid
        while cur:
            if cur in seen_chain:
                errors.append(f"Cycle detected in primary_axis involving '{cur}': {' -> '.join(seen_chain + [cur])}")
                break
            seen_chain.append(cur)
            if cur == root_id:
                max_depth = max(max_depth, len(seen_chain) - 1)
                break
            parent = nodes_by_id.get(cur, {}).get("parent_id", "")
            if not parent or parent not in nodes_by_id:
                break
            cur = parent

    if max_depth < 1 and len(nodes_by_id) > 0:
        errors.append("primary_axis must define at least 1 leaf level beneath root_id")

    leaf_ids = [nid for nid in nodes_by_id if nid != root_id and len(children_by_id.get(nid, [])) == 0]
    leaf_set = set(leaf_ids)
    if not leaf_ids:
        errors.append("primary_axis has 0 leaf nodes")

    orth_raw = dag.get("orthogonal_axes") if isinstance(dag.get("orthogonal_axes"), dict) else {}
    orth_vocab: dict[str, set[str]] = {
        str(ax).strip(): {str(v).strip() for v in (vals or []) if str(v).strip()}
        for ax, vals in orth_raw.items()
        if str(ax).strip() and isinstance(vals, list)
    }
    if not orth_vocab:
        warnings.append("taxonomy_dag.json defines 0 orthogonal_axes; multi-axis surveys recommend >= 1 orthogonal dimension")

    # Validate paper_taxonomy_map.csv columns & overflow
    if map_rows:
        first_keys = set(map_rows[0].keys())
        missing_cols = [c for c in REQUIRED_MAP_COLUMNS if c not in first_keys]
        if missing_cols:
            errors.append(f"paper_taxonomy_map.csv missing required columns: {missing_cols}")
        for idx, r in enumerate(map_rows, start=2):
            if None in r and r[None]:
                errors.append(f"paper_taxonomy_map.csv line {idx} has unquoted extra comma overflow: {r[None]}")

    papers_by_leaf: dict[str, list[str]] = {lid: [] for lid in leaf_ids}
    seen_rids: set[str] = set()
    duplicate_primary_ids: list[str] = []
    orphan_non_keep_ids: list[str] = []
    invalid_leaf_assignments: list[dict[str, str]] = []
    invalid_secondary_tags: list[dict[str, str]] = []

    for r in map_rows:
        rid = _cell(r, "record_id")
        if not rid:
            continue
        if rid in seen_rids:
            if rid not in duplicate_primary_ids:
                duplicate_primary_ids.append(rid)
            continue
        seen_rids.add(rid)
        if rid not in keep_set:
            orphan_non_keep_ids.append(rid)
            continue

        lid = _cell(r, "primary_leaf_id")
        if lid not in leaf_set:
            invalid_leaf_assignments.append({"record_id": rid, "primary_leaf_id": lid})
        else:
            papers_by_leaf[lid].append(rid)

        sec_raw = _cell(r, "secondary_tags")
        if orth_vocab and not sec_raw:
            warnings.append(f"{rid} has empty secondary_tags despite orthogonal_axes being declared")
        for tok in [t.strip() for t in sec_raw.split(";") if t.strip()]:
            if "=" not in tok:
                invalid_secondary_tags.append({"record_id": rid, "tag": tok, "reason": "expected axis=value"})
                continue
            ax, val = [p.strip() for p in tok.split("=", 1)]
            if ax not in orth_vocab:
                invalid_secondary_tags.append({"record_id": rid, "tag": tok, "reason": f"unknown axis '{ax}'"})
            elif val not in orth_vocab[ax]:
                invalid_secondary_tags.append({"record_id": rid, "tag": tok, "reason": f"value '{val}' not in {sorted(orth_vocab[ax])}"})

        for desc_col in ("paradigm_era", "core_operator", "evaluation_regime", "key_limitation_tag"):
            if len(_cell(r, desc_col)) < 2:
                errors.append(f"{rid} has empty '{desc_col}' in paper_taxonomy_map.csv")

    mapped_valid_ids = {rid for rids in papers_by_leaf.values() for rid in rids}
    unmapped_keep_ids = [rid for rid in keep_ids if rid not in mapped_valid_ids]

    if unmapped_keep_ids:
        errors.append(f"Primary taxonomy missing {len(unmapped_keep_ids)} kept study(ies): {unmapped_keep_ids}")
    if duplicate_primary_ids:
        errors.append(f"Duplicate primary assignments violate mutual exclusivity: {duplicate_primary_ids}")
    if orphan_non_keep_ids:
        errors.append(f"Non-keep/excluded record_id(s) present in paper_taxonomy_map.csv: {orphan_non_keep_ids}")
    if invalid_leaf_assignments:
        errors.append(f"Invalid or non-leaf primary_leaf_id assignment(s): {invalid_leaf_assignments}")
    if invalid_secondary_tags:
        errors.append(f"Invalid orthogonal secondary_tags: {invalid_secondary_tags}")

    # Compute subtree counts and node densities rho(n)
    memo_counts: dict[str, int] = {}

    def _subtree_count(nid: str, visiting: set[str]) -> int:
        if nid in memo_counts:
            return memo_counts[nid]
        if nid in visiting:
            return 0
        if nid in leaf_set:
            cnt = len(papers_by_leaf.get(nid, []))
        else:
            cnt = sum(_subtree_count(ch, visiting | {nid}) for ch in children_by_id.get(nid, []))
        memo_counts[nid] = cnt
        return cnt

    node_densities: list[dict[str, object]] = []
    underpopulated_leaves: list[str] = []
    overconcentrated_leaves: list[dict[str, object]] = []
    denom = float(max(1, total_keep))

    for nid, nd in nodes_by_id.items():
        cnt = _subtree_count(nid, set())
        rho = round(cnt / denom, 4)
        is_leaf = nid in leaf_set
        node_densities.append(
            {
                "node_id": nid,
                "parent_id": nd["parent_id"],
                "is_leaf": is_leaf,
                "title_en": nd["title_en"],
                "title_zh": nd["title_zh"],
                "study_count": cnt,
                "rho_density": rho,
                "record_ids": papers_by_leaf.get(nid, []) if is_leaf else [],
            }
        )
        if is_leaf:
            if cnt < max(1, int(min_leaf_size)):
                underpopulated_leaves.append(nid)
            if len(leaf_ids) >= 2 and total_keep >= 4 and rho > float(max_leaf_share):
                overconcentrated_leaves.append({"leaf_id": nid, "rho_density": rho, "max_leaf_share": max_leaf_share})

    if underpopulated_leaves:
        errors.append(f"Leaf node(s) below --min-leaf-size ({min_leaf_size}): {underpopulated_leaves}")
    if overconcentrated_leaves:
        warnings.append(
            f"Leaf concentration exceeds --max-leaf-share ({max_leaf_share}): {overconcentrated_leaves}"
        )

    unmapped_residual = round(len(unmapped_keep_ids) / denom, 4)
    return {
        "status": "fail" if errors else ("warning" if warnings else "pass"),
        "summary": {
            "total_keep_studies": total_keep,
            "mapped_keep_studies": len(mapped_valid_ids),
            "primary_coverage_ratio": round(len(mapped_valid_ids) / denom, 4) if total_keep else 0.0,
            "unmapped_residual_rho_tilde": unmapped_residual,
            "total_nodes": len(nodes_by_id),
            "leaf_count": len(leaf_ids),
            "tree_depth": max_depth,
            "orthogonal_axes_count": len(orth_vocab),
            "errors": len(errors),
            "warnings": len(warnings),
        },
        "unmapped_keep_ids": unmapped_keep_ids,
        "duplicate_primary_ids": duplicate_primary_ids,
        "orphan_non_keep_ids": orphan_non_keep_ids,
        "node_densities": node_densities,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--dag", help="Path to taxonomy_dag.json (default: <project_dir>/survey/taxonomy_dag.json)")
    parser.add_argument("--map", help="Path to paper_taxonomy_map.csv (default: <project_dir>/survey/paper_taxonomy_map.csv)")
    parser.add_argument("--min-leaf-size", type=int, default=1, help="Minimum studies required per primary leaf (default: 1)")
    parser.add_argument("--max-leaf-share", type=float, default=0.60, help="Warn if one leaf holds > share of corpus (default: 0.60)")
    parser.add_argument("--strict", action="store_true", help="Fail on any structural error (balance skew remains advisory unless empty leaf)")
    parser.add_argument("--output", help="Output JSON report path (default: <project_dir>/survey/taxonomy_coverage_report.json)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    survey_dir = project / "survey"
    dag_path = Path(args.dag).expanduser().resolve() if args.dag else (survey_dir / "taxonomy_dag.json")
    map_path = Path(args.map).expanduser().resolve() if args.map else (survey_dir / "paper_taxonomy_map.csv")
    out_path = Path(args.output).expanduser().resolve() if args.output else (survey_dir / "taxonomy_coverage_report.json")

    if not dag_path.is_file() or not map_path.is_file():
        print(
            json.dumps(
                {"status": "error", "error": f"Missing taxonomy_dag.json or paper_taxonomy_map.csv in {survey_dir}"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    dag = json.loads(dag_path.read_text(encoding="utf-8"))
    map_rows = read_csv_rows(map_path)
    screening = read_csv_rows(project / "screening.csv")
    report = evaluate_taxonomy_coverage(
        dag=dag,
        map_rows=map_rows,
        screening_rows=screening,
        min_leaf_size=args.min_leaf_size,
        max_leaf_share=args.max_leaf_share,
    )
    report["project_dir"] = str(project)
    atomic_write_json(out_path, report, project_dir=project, caller="check_taxonomy_coverage.py")
    record_verification_tool(survey_dir / "survey_metadata.json", "check_taxonomy_coverage.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["summary"]["errors"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
