#!/usr/bin/env python3
"""Migrate a v2.x lit-review-v2 project directory to the v3.0 evidence-lit-review schema."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_csv, atomic_write_json, atomic_write_text, read_csv_rows
    from schema import (
        CSV_SCHEMAS,
        SCHEMA_VERSION,
        default_ai_disclosure,
        extract_arxiv_and_openreview,
        record_verification_tool,
        write_project_datapackage,
    )
except ImportError:  # pragma: no cover
    from .atomic_io import atomic_write_csv, atomic_write_json, atomic_write_text, read_csv_rows
    from .schema import (
        CSV_SCHEMAS,
        SCHEMA_VERSION,
        default_ai_disclosure,
        extract_arxiv_and_openreview,
        record_verification_tool,
        write_project_datapackage,
    )

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
AI_DISCLOSURE_MARKER_RE = re.compile(
    r"AI\s*辅助|人工复核|AI[- ]assist|human\s+verif|Cochrane[\s\-]+RAISE|PRISMA-AI|PRISMA-trAIce",
    re.IGNORECASE,
)


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    atomic_write_csv(path, fieldnames, rows, project_dir=path.parent, caller="migrate_v2_to_v3.py")


def infer_search_method(row: dict[str, str]) -> str:
    existing = cell(row, "search_method")
    if existing in {"keyword_search", "backward_snowball", "forward_snowball", "seed_import", "manual_seed"}:
        return existing
    combined = f"{cell(row, 'source')} {cell(row, 'query_or_seed')} {cell(row, 'notes')}".lower()
    if "bibtex import" in combined or "seed bibtex" in combined:
        return "seed_import"
    if "backward" in combined or "reference" in combined and "snowball" in combined:
        return "backward_snowball"
    if "forward" in combined or "citing" in combined or "snowball" in combined:
        return "forward_snowball"
    if "manual seed" in combined or "user-supplied" in combined:
        return "manual_seed"
    return "keyword_search"


def normalize_enum_val(col: str, val: str) -> str:
    v = (val or "").strip()
    if col in {"methodological_quality", "confidence"} and v == "higher":
        return "high"
    if col == "partial_dependency" and v == "moderate":
        return "medium"
    return v


def inject_draft_disclosure_if_missing(draft_text: str, model_name: str) -> str:
    if AI_DISCLOSURE_MARKER_RE.search(draft_text):
        return draft_text
    is_zh = bool(CJK_RE.search(draft_text))
    model_label = model_name or "AI research assistant"
    if is_zh:
        note_block = (
            "\n\n### AI 辅助与人工复核声明\n\n"
            f"本综述采用 `{model_label}` 配合 `evidence-lit-review` 确定性脚本开展结构化检索筛选、证据提取与草稿综合（遵循 Cochrane RAISE 2026 与 PRISMA-AI 透明报告原则）；"
            "当前人工复核状态见 `metadata.json`（`human_verification_status`），最终学术判断与原文核验责任由人类研究者承担。\n"
        )
        m = re.search(r"^(##\s+3\.\s+.+)$", draft_text, re.MULTILINE)
    else:
        note_block = (
            "\n\n### AI Assistance and Human Verification Disclosure\n\n"
            f"This review used `{model_label}` with `evidence-lit-review` deterministic scripts for structured screening, extraction, and synthesis "
            "(aligned with Cochrane RAISE 2026 and PRISMA-AI reporting principles); see `metadata.json` for `human_verification_status`. "
            "Human researchers retain final accountability for source verification.\n"
        )
        m = re.search(r"^(##\s+3\.\s+.+)$", draft_text, re.MULTILINE)

    if m:
        return draft_text[: m.start()].rstrip() + note_block + "\n" + draft_text[m.start() :]
    ref_m = re.search(r"^(##\s+(?:参考文献|References)\s*)$", draft_text, re.MULTILINE)
    if ref_m:
        return draft_text[: ref_m.start()].rstrip() + note_block + "\n" + draft_text[ref_m.start() :]
    return draft_text.rstrip() + note_block


def migrate_project(
    source_dir: Path,
    target_dir: Path,
    *,
    ai_model: str = "migrated-from-v2",
) -> dict[str, object]:
    if source_dir.resolve() != target_dir.resolve():
        if target_dir.exists() and any(target_dir.iterdir()):
            raise SystemExit(f"Refusing to overwrite non-empty target directory: {target_dir}")
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        if target_dir.exists():
            target_dir.rmdir()
        shutil.copytree(source_dir, target_dir)

    sc_path = target_dir / "screening.csv"
    ev_path = target_dir / "evidence_table.csv"
    sl_path = target_dir / "search_log.csv"
    cmp_path = target_dir / "comparison_matrix.csv"
    cl_path = target_dir / "claim_registry.csv"
    cnf_path = target_dir / "conflict_matrix.csv"
    rt_path = target_dir / "evidence_matrix_by_route.csv"
    bm_path = target_dir / "bibliometrics.csv"
    old_cc_path = target_dir / "claim_confidence.csv"
    meta_path = target_dir / "metadata.json"
    draft_path = target_dir / "review_draft.md"

    screening = read_csv_rows(sc_path)
    evidence = read_csv_rows(ev_path)
    ev_by_id = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}

    # 1. Backfill bibliographic columns from v2 evidence_table into screening & extract arxiv_id/openreview_id
    migrated_sc: list[dict[str, object]] = []
    for sc in screening:
        rid = cell(sc, "record_id")
        ev = ev_by_id.get(rid, {})
        doi = cell(sc, "doi") or cell(ev, "doi")
        url = cell(sc, "source_url") or cell(ev, "source_url")
        arxiv_id, openreview_id = extract_arxiv_and_openreview(
            doi, url, cell(sc, "arxiv_id"), cell(sc, "openreview_id")
        )
        new_sc = {f: cell(sc, f) for f in CSV_SCHEMAS["screening.csv"]}
        for shared in ("study_id", "title", "authors", "year", "venue"):
            if not new_sc[shared] and cell(ev, shared):
                new_sc[shared] = cell(ev, shared)
        new_sc["doi"] = doi
        new_sc["source_url"] = url
        new_sc["arxiv_id"] = arxiv_id
        new_sc["openreview_id"] = openreview_id
        migrated_sc.append(new_sc)
    write_csv_rows(sc_path, CSV_SCHEMAS["screening.csv"], migrated_sc)

    # 2. Slim evidence_table.csv to 21 analytical columns & normalize enums
    migrated_ev: list[dict[str, object]] = []
    for ev in evidence:
        new_ev = {f: cell(ev, f) for f in CSV_SCHEMAS["evidence_table.csv"]}
        new_ev["methodological_quality"] = normalize_enum_val("methodological_quality", str(new_ev["methodological_quality"]))
        migrated_ev.append(new_ev)
    write_csv_rows(ev_path, CSV_SCHEMAS["evidence_table.csv"], migrated_ev)

    # 3. Upgrade search_log.csv (+search_method)
    search_log = read_csv_rows(sl_path)
    migrated_sl: list[dict[str, object]] = []
    for sl in search_log:
        new_sl = {f: cell(sl, f) for f in CSV_SCHEMAS["search_log.csv"]}
        new_sl["search_method"] = infer_search_method(sl)
        migrated_sl.append(new_sl)
    write_csv_rows(sl_path, CSV_SCHEMAS["search_log.csv"], migrated_sl)

    # 4. Upgrade comparison_matrix.csv (split -> split_or_design, adaptation_protocol -> protocol_or_regime)
    comparisons = read_csv_rows(cmp_path)
    migrated_cmp: list[dict[str, object]] = []
    for cmp_row in comparisons:
        new_cmp = {f: cell(cmp_row, f) for f in CSV_SCHEMAS["comparison_matrix.csv"]}
        if not new_cmp["split_or_design"]:
            new_cmp["split_or_design"] = cell(cmp_row, "split")
        if not new_cmp["protocol_or_regime"]:
            new_cmp["protocol_or_regime"] = cell(cmp_row, "adaptation_protocol")
        migrated_cmp.append(new_cmp)
    write_csv_rows(cmp_path, CSV_SCHEMAS["comparison_matrix.csv"], migrated_cmp)

    # 5. Normalize legacy enums in claim_registry, conflict_matrix, evidence_matrix_by_route
    for path, schema_key in (
        (cl_path, "claim_registry.csv"),
        (cnf_path, "conflict_matrix.csv"),
        (rt_path, "evidence_matrix_by_route.csv"),
    ):
        if path.exists():
            rows = read_csv_rows(path)
            cleaned = []
            for r in rows:
                nr = {f: normalize_enum_val(f, cell(r, f)) for f in CSV_SCHEMAS[schema_key]}
                cleaned.append(nr)
            write_csv_rows(path, CSV_SCHEMAS[schema_key], cleaned)

    # 6. Slim bibliometrics.csv (-study_id)
    if bm_path.exists():
        bm_rows = read_csv_rows(bm_path)
        migrated_bm = [{f: cell(r, f) for f in CSV_SCHEMAS["bibliometrics.csv"]} for r in bm_rows]
        write_csv_rows(bm_path, CSV_SCHEMAS["bibliometrics.csv"], migrated_bm)

    # 7. Delete obsolete claim_confidence.csv
    removed_claim_conf = False
    if old_cc_path.exists():
        old_cc_path.unlink()
        removed_claim_conf = True

    # 8. Upgrade metadata.json (+schema_version, +ai_assistance_disclosure, review_type normalization)
    model_used = ai_model or "migrated-from-v2"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["schema_version"] = SCHEMA_VERSION
        if meta.get("search_mode") == "targeted" and meta.get("review_type") == "structured evidence review":
            meta["review_type"] = "targeted evidence review"
        disc = meta.get("ai_assistance_disclosure")
        if not isinstance(disc, dict):
            meta["ai_assistance_disclosure"] = default_ai_disclosure(
                model_or_agent=model_used,
                initial_tool="migrate_v2_to_v3.py",
            )
        else:
            if not disc.get("model_or_agent"):
                disc["model_or_agent"] = model_used
        atomic_write_json(meta_path, meta, project_dir=target_dir, caller="migrate_v2_to_v3.py")
        record_verification_tool(meta_path, "migrate_v2_to_v3.py")

    # 9. Inject transparent AI disclosure subsection in review_draft.md if absent
    if draft_path.exists():
        draft_txt = draft_path.read_text(encoding="utf-8")
        updated_draft = inject_draft_disclosure_if_missing(draft_txt, model_used)
        if updated_draft != draft_txt:
            atomic_write_text(draft_path, updated_draft, encoding="utf-8", project_dir=target_dir, caller="migrate_v2_to_v3.py")

    write_project_datapackage(target_dir, caller="migrate_v2_to_v3.py")

    # 10. Re-run sync_derived.py to regenerate v3 reference_map.csv, coverage_audit.csv, .bib, and .csl.json
    try:
        from sync_derived import main as sync_main
    except ImportError:  # pragma: no cover
        from .sync_derived import main as sync_main
    sync_main([str(target_dir)])

    return {
        "source_dir": str(source_dir),
        "target_dir": str(target_dir),
        "schema_version": SCHEMA_VERSION,
        "screening_rows": len(migrated_sc),
        "evidence_rows": len(migrated_ev),
        "removed_claim_confidence_csv": removed_claim_conf,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", help="Existing v2.x review project directory")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", help="Destination directory for the migrated v3.0 project")
    group.add_argument("--in-place", action="store_true", help="Migrate the project directory in place")
    parser.add_argument(
        "--ai-model",
        default="migrated-from-v2",
        help="Model/agent label to record in metadata.json ai_assistance_disclosure if not already present",
    )
    args = parser.parse_args(argv)

    src = Path(args.source_dir).expanduser().resolve()
    if not src.is_dir():
        raise SystemExit(f"Source directory does not exist: {src}")
    dst = src if args.in_place else Path(args.output).expanduser().resolve()

    summary = migrate_project(src, dst, ai_model=args.ai_model)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
