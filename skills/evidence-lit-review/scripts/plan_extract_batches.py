#!/usr/bin/env python3
"""Cross-host Map-Reduce batch planner, merger, and cross-batch drift auditor for evidence-lit-review."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import sys
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

_SCRIPT_DIR_PATH = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR_PATH / "_vendor"), str(_SCRIPT_DIR_PATH)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from atomic_io import atomic_write_json, atomic_write_text, read_csv_rows
    from evidence_core.llm_batch_runner import run_api_batches
    from schema import CSV_SCHEMAS, ENUM_SCHEMAS, record_verification_tool
    from upsert_records import parse_input_records, upsert_table
except ImportError:  # pragma: no cover
    from .atomic_io import atomic_write_json, atomic_write_text, read_csv_rows
    from evidence_core.llm_batch_runner import run_api_batches
    from .schema import CSV_SCHEMAS, ENUM_SCHEMAS, record_verification_tool
    from .upsert_records import parse_input_records, upsert_table

TRUNCATED_HINT_RE = re.compile(r"\[\s*truncated\b[^\]]*--show-section\s+\"([^\"]+)\"", re.IGNORECASE)
TRUNCATED_ANY_RE = re.compile(r"\[\s*truncated\b", re.IGNORECASE)
SEC_NUM_TOKEN_RE = re.compile(r"\b(\d+(?:\.\d+){0,2}|[A-Z]\.\d+|[IVX]+(?:\.[A-Z])?)\b")


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def detect_truncated_sections_in_card(card_path: Path) -> list[dict[str, str]]:
    """Inspect a cached <record_id>.md file and return headings whose excerpt was truncated."""
    if not card_path.is_file():
        return []
    text = card_path.read_text(encoding="utf-8", errors="replace")
    sec_start = text.find("## Section Excerpts")
    if sec_start == -1:
        return []
    body = text[sec_start:]
    truncated: list[dict[str, str]] = []
    for block in re.split(r"(?m)^(?=###\s+)", body):
        if not block.startswith("### "):
            continue
        nl = block.find("\n")
        heading = (block[4:nl] if nl != -1 else block[4:]).strip()
        sec_text = block[nl + 1 :] if nl != -1 else ""
        if TRUNCATED_ANY_RE.search(sec_text):
            hm = TRUNCATED_HINT_RE.search(sec_text)
            hint = hm.group(1) if hm else heading[:24]
            truncated.append({"heading": heading, "hint": hint})
    return truncated


def stratified_batches(rows: list[dict[str, str]], batch_size: int) -> list[list[dict[str, str]]]:
    """Interleave records sorted by (document_type, year, record_id) into balanced batches."""
    if not rows:
        return []
    size = max(1, batch_size)
    num_batches = max(1, math.ceil(len(rows) / size))
    ordered = sorted(
        rows,
        key=lambda r: (
            cell(r, "document_type").lower(),
            cell(r, "year"),
            cell(r, "record_id"),
        ),
    )
    buckets: list[list[dict[str, str]]] = [[] for _ in range(num_batches)]
    for idx, row in enumerate(ordered):
        buckets[idx % num_batches].append(row)
    return [b for b in buckets if b]


def render_batch_brief(
    *,
    batch_id: str,
    topic: str,
    project: Path,
    output_json: Path,
    locked_routes: list[str],
    cards: list[dict[str, object]],
) -> str:
    lines = [
        f"# Extraction Brief: {batch_id}",
        "",
        f"- **Topic**: {topic or '(see metadata.json)'}",
        f"- **Project Directory**: `{project}`",
        f"- **Target Output JSON**: `{output_json}`",
        f"- **Assigned Papers ({len(cards)})**: {', '.join(str(c['record_id']) for c in cards)}",
        "",
        "## Locked Technical Route Vocabulary",
        "",
    ]
    if locked_routes:
        lines.append("Assign each record's `technical_route` to one of the locked normalized route keys below (if a paper truly requires a new route, propose one concise kebab-case key and flag it for Reduce reconciliation):")
        lines.append("")
        for route in locked_routes:
            lines.append(f"- `{route}`")
    else:
        lines.append("No routes pre-locked yet. Use concise, reusable kebab-case route keys (e.g. `ppr-memory-graph`) and keep them consistent across papers in this batch.")
    lines.extend(
        [
            "",
            "## Extraction & Quality Calibration Rubric",
            "",
            "1. **Output Format**: Write a UTF-8 JSON array to the Target Output JSON path containing one object per assigned `record_id`, using the 21 `evidence_table.csv` columns (`record_id`, `ref_no`, `cite_key`, `technical_route`, `research_question`, `study_type`, `datasets`, `method`, `comparators`, `outcomes`, `key_findings`, `limitations`, `review_relevance`, `evidence_strength`, `evidence_direction`, `evidence_checked`, `evidence_locator`, `methodological_quality`, `quality_flags`, `comparison_validity`, `citable_claim`).",
            "2. **Strict `strong` vs `partial` Gate**: Mark `evidence_strength = \"strong\"` ONLY when accessible full-text sections/tables/figures were inspected and cited in `evidence_locator` (e.g., `Sec. 4.2, Table 2`). If only an abstract/metadata card is available, mark `evidence_strength = \"partial\"` and fill both `verified:` and `not_verified:` inside `evidence_checked`.",
            "3. **Independent 4-Point `methodological_quality` Rubric** (`high`, `moderate`, `low`, `unclear`): Rate independently of `evidence_strength` across (a) evaluation realism, (b) baseline/ablation completeness, (c) split/leakage/design transparency, and (d) uncertainty/limitation reporting.",
            "4. **Anti-Boilerplate & Numeric Fidelity**: Keep `method`, `key_findings`, and `citable_claim` distinct and paper-specific. Copy empirical metrics verbatim from the cached tables/sections; if a needed section is truncated in `<record_id>.md`, run `--show-section` or read `<record_id>.full.md` before recording numbers.",
            "",
            "## Assigned Papers & Input Cards",
            "",
        ]
    )

    for idx, c in enumerate(cards, start=1):
        rid = str(c["record_id"])
        lines.append(f"### {idx}. {rid} — {c['title']}")
        lines.append("")
        lines.append(
            f"- **Bibliographic**: {c['authors']} ({c['year']}), *{c['venue']}* | `{c['document_type']}` | `full_text_status={c['full_text_status']}`"
        )
        lines.append(f"- **Working Card**: `{c['card_path']}` (exists: `{c['card_exists']}`)")
        if c.get("full_card_path"):
            lines.append(f"- **Lossless Archive**: `{c['full_card_path']}`")
        truncs = c.get("truncated_sections") or []
        if truncs:
            hints = "; ".join(f'`{t["heading"]}` -> `--show-section "{t["hint"]}"`' for t in truncs[:5])
            lines.append(f"- **Truncated Sections Drill-Down**: {hints}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def plan_batches(
    project: Path,
    *,
    batch_size: int = 4,
    routes_arg: str | None = None,
    unextracted_only: bool = False,
    batches_dir: Path | None = None,
) -> dict[str, object]:
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    route_rows = read_csv_rows(project / "evidence_matrix_by_route.csv")
    meta_path = project / "metadata.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    topic = str(metadata.get("topic") or "")

    keep_rows = [r for r in screening if cell(r, "final_decision") == "keep" and cell(r, "record_id")]
    extracted_ids = {
        cell(r, "record_id")
        for r in evidence
        if cell(r, "record_id") and cell(r, "method") and cell(r, "key_findings")
    }
    target_rows = [r for r in keep_rows if cell(r, "record_id") not in extracted_ids] if unextracted_only else keep_rows

    # Build locked route vocabulary
    locked_routes: list[str] = []
    seen_routes: set[str] = set()
    for candidate_route in [
        *[tok.strip() for tok in (routes_arg or "").split(",") if tok.strip()],
        *[cell(r, "technical_route") for r in route_rows if cell(r, "technical_route")],
        *[cell(r, "technical_route") for r in evidence if cell(r, "technical_route")],
    ]:
        if candidate_route not in seen_routes:
            seen_routes.add(candidate_route)
            locked_routes.append(candidate_route)

    cache_dir = project / "_fulltext_cache"
    out_dir = batches_dir if batches_dir else (project / "_batches")
    out_dir.mkdir(parents=True, exist_ok=True)

    buckets = stratified_batches(target_rows, batch_size)
    enum_constraints = {k: sorted(v) for k, v in ENUM_SCHEMAS["evidence_table.csv"].items()}
    required_cols = list(CSV_SCHEMAS["evidence_table.csv"])

    batch_descriptors: list[dict[str, object]] = []
    for idx, bucket in enumerate(buckets, start=1):
        batch_id = f"batch_{idx:02d}"
        brief_path = out_dir / f"{batch_id}_brief.md"
        output_json = out_dir / f"{batch_id}_evidence.json"

        input_cards: list[dict[str, object]] = []
        for row in bucket:
            rid = cell(row, "record_id")
            card_path = cache_dir / f"{rid}.md"
            full_path = cache_dir / f"{rid}.full.md"
            truncs = detect_truncated_sections_in_card(card_path)
            input_cards.append(
                {
                    "record_id": rid,
                    "title": cell(row, "title"),
                    "authors": cell(row, "authors"),
                    "year": cell(row, "year"),
                    "venue": cell(row, "venue"),
                    "document_type": cell(row, "document_type"),
                    "full_text_status": cell(row, "full_text_status") or "not_checked",
                    "card_path": str(card_path),
                    "card_exists": card_path.is_file(),
                    "full_card_path": str(full_path) if full_path.is_file() else "",
                    "truncated_sections": truncs,
                }
            )

        brief_md = render_batch_brief(
            batch_id=batch_id,
            topic=topic,
            project=project,
            output_json=output_json,
            locked_routes=locked_routes,
            cards=input_cards,
        )
        brief_path.write_text(brief_md, encoding="utf-8")

        batch_descriptors.append(
            {
                "batch_id": batch_id,
                "record_ids": [cell(r, "record_id") for r in bucket],
                "brief_path": str(brief_path),
                "output_json": str(output_json),
                "input_cards": input_cards,
                "required_columns": required_cols,
                "enum_constraints": enum_constraints,
            }
        )

    plan = {
        "schema_version": "1.0",
        "runner_contract": "evidence-lit-review-map-reduce-v1",
        "project_dir": str(project),
        "batches_dir": str(out_dir),
        "topic": topic,
        "created_date": date.today().isoformat(),
        "batch_size": batch_size,
        "unextracted_only": unextracted_only,
        "total_keep": len(keep_rows),
        "total_targeted": len(target_rows),
        "batch_count": len(batch_descriptors),
        "locked_routes": locked_routes,
        "required_columns": required_cols,
        "enum_constraints": enum_constraints,
        "batches": batch_descriptors,
    }
    plan_path = out_dir / "batch_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_verification_tool(meta_path, "plan_extract_batches.py")
    return plan


def locator_matches_heading(locator: str, heading: str) -> bool:
    loc = (locator or "").strip().lower()
    hd = (heading or "").strip().lower()
    if not loc or not hd:
        return False
    # Match explicit section numbers like 4.2, 4.3, A.1, IV
    hd_nums = {m.group(1).lower() for m in SEC_NUM_TOKEN_RE.finditer(heading)}
    loc_nums = {m.group(1).lower() for m in SEC_NUM_TOKEN_RE.finditer(locator)}
    # Only consider dotted section numbers or sec-prefixed numbers to avoid matching "Table 2" with "2 Related Work"
    dotted_overlap = {n for n in (hd_nums & loc_nums) if "." in n}
    if dotted_overlap:
        return True
    for num in hd_nums:
        if re.search(rf"\b(?:sec(?:tion)?\.?|§)\s*{re.escape(num)}\b", loc, re.IGNORECASE):
            return True
        if re.search(rf"第\s*{re.escape(num)}\s*节", loc):
            return True
    # Match distinctive multi-char heading words (>=5 chars)
    stop = {"section", "introduction", "related", "table", "figure", "results", "methods", "paper"}
    hd_words = [w for w in re.findall(r"[a-z]{5,}", hd) if w not in stop]
    if hd_words and any(re.search(rf"\b{re.escape(w)}\b", loc) for w in hd_words):
        return True
    return False


def audit_batches(
    project: Path,
    *,
    batches_dir: Path | None = None,
    batch_assignments: dict[str, list[str]] | None = None,
    locked_routes_override: list[str] | None = None,
) -> dict[str, object]:
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    cache_dir = project / "_fulltext_cache"
    out_dir = batches_dir if batches_dir else (project / "_batches")
    out_dir.mkdir(parents=True, exist_ok=True)
    plan_path = out_dir / "batch_plan.json"

    plan_data: dict[str, object] = {}
    if plan_path.is_file():
        try:
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            plan_data = {}

    keep_ids = [cell(r, "record_id") for r in screening if cell(r, "final_decision") == "keep" and cell(r, "record_id")]
    ev_by_rid = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}

    # Determine batch grouping
    groups: dict[str, list[str]] = {}
    if batch_assignments:
        groups = batch_assignments
    elif isinstance(plan_data.get("batches"), list) and plan_data["batches"]:
        for b in plan_data["batches"]:
            if isinstance(b, dict) and b.get("batch_id"):
                groups[str(b["batch_id"])] = [str(r) for r in (b.get("record_ids") or [])]
    else:
        # Synthesize virtual sequential batches of 4 so --audit-only works on any existing project
        seq_ids = [cell(r, "record_id") for r in evidence if cell(r, "record_id")]
        for i in range(0, len(seq_ids), 4):
            groups[f"virtual_batch_{i // 4 + 1:02d}"] = seq_ids[i : i + 4]

    locked_routes = (
        locked_routes_override
        if locked_routes_override is not None
        else [str(x) for x in (plan_data.get("locked_routes") or []) if str(x).strip()]
    )

    warnings: list[dict[str, object]] = []

    # Check 1: Missing extractions
    missing_ids = [
        rid
        for rid in keep_ids
        if rid not in ev_by_rid or not cell(ev_by_rid[rid], "method") or not cell(ev_by_rid[rid], "key_findings")
    ]
    if missing_ids:
        warnings.append(
            {
                "check": "missing_extractions",
                "severity": "warning",
                "details": missing_ids,
                "message": f"{len(missing_ids)} kept record(s) are missing complete method/key_findings in evidence_table.csv: {missing_ids}",
            }
        )

    # Check 2: Route vocabulary fragmentation (unregistered routes + near-duplicate route names)
    used_routes = sorted({cell(r, "technical_route") for r in evidence if cell(r, "technical_route")})
    unregistered_routes = [rt for rt in used_routes if locked_routes and rt not in locked_routes]
    if unregistered_routes:
        warnings.append(
            {
                "check": "route_vocabulary_drift",
                "severity": "warning",
                "details": unregistered_routes,
                "message": f"Found route key(s) outside locked vocabulary ({locked_routes}): {unregistered_routes}",
            }
        )

    near_duplicate_routes: list[dict[str, object]] = []
    for i in range(len(used_routes)):
        for j in range(i + 1, len(used_routes)):
            a, b = used_routes[i], used_routes[j]
            sim = SequenceMatcher(None, a.lower(), b.lower()).ratio()
            if sim >= 0.78:
                near_duplicate_routes.append({"route_a": a, "route_b": b, "similarity": round(sim, 3)})
    if near_duplicate_routes:
        warnings.append(
            {
                "check": "route_near_duplicates",
                "severity": "warning",
                "details": near_duplicate_routes,
                "message": f"Detected near-duplicate technical_route names (possible cross-batch synonym split): {near_duplicate_routes}",
            }
        )

    # Check 3: Cross-batch quality rating skew
    batch_stats: list[dict[str, object]] = []
    high_shares_eligible: list[tuple[str, float]] = []
    depth_means_eligible: list[tuple[str, float]] = []

    for bid, rids in groups.items():
        rows_in_batch = [ev_by_rid[rid] for rid in rids if rid in ev_by_rid]
        if not rows_in_batch:
            continue
        qual_counts: dict[str, int] = {}
        depths: list[int] = []
        for r in rows_in_batch:
            q = cell(r, "methodological_quality") or "blank"
            qual_counts[q] = qual_counts.get(q, 0) + 1
            depth = len(cell(r, "method")) + len(cell(r, "key_findings")) + len(cell(r, "limitations"))
            depths.append(depth)
        high_share = qual_counts.get("high", 0) / len(rows_in_batch)
        mean_depth = sum(depths) / len(depths)
        batch_stats.append(
            {
                "batch_id": bid,
                "record_count": len(rows_in_batch),
                "quality_counts": qual_counts,
                "high_share": round(high_share, 3),
                "mean_analytical_chars": round(mean_depth, 1),
            }
        )
        if len(rows_in_batch) >= 3:
            high_shares_eligible.append((bid, high_share))
        if len(rows_in_batch) >= 2:
            depth_means_eligible.append((bid, mean_depth))

    if len(high_shares_eligible) >= 2:
        all_high = [bid for bid, sh in high_shares_eligible if sh >= 0.999]
        zero_high = [bid for bid, sh in high_shares_eligible if sh <= 0.001]
        if all_high and zero_high:
            warnings.append(
                {
                    "check": "quality_rating_skew",
                    "severity": "warning",
                    "details": {"100pct_high_batches": all_high, "0pct_high_batches": zero_high},
                    "message": (
                        f"Cross-batch methodological_quality skew detected: {all_high} rated 100% 'high' "
                        f"while {zero_high} rated 0% 'high'; recalibrate ratings across batches."
                    ),
                }
            )

    # Check 4: Late-batch extraction fatigue
    if len(depth_means_eligible) >= 2:
        med_depth = statistics.median(val for _, val in depth_means_eligible)
        if med_depth > 0:
            fatigued = [
                {"batch_id": bid, "mean_chars": round(val, 1), "median_chars": round(med_depth, 1)}
                for bid, val in depth_means_eligible
                if val < 0.50 * med_depth
            ]
            if fatigued:
                warnings.append(
                    {
                        "check": "extraction_fatigue",
                        "severity": "warning",
                        "details": fatigued,
                        "message": (
                            f"Extraction depth drop (<50% of project batch median {med_depth:.0f} chars) "
                            f"detected in {fatigued}; inspect for batch fatigue."
                        ),
                    }
                )

    # Check 5: Truncated-section blind citation
    truncated_hits: list[dict[str, object]] = []
    for rid, row in ev_by_rid.items():
        if cell(row, "evidence_strength") != "strong":
            continue
        locator = cell(row, "evidence_locator")
        if not locator:
            continue
        card_path = cache_dir / f"{rid}.md"
        truncs = detect_truncated_sections_in_card(card_path)
        for tr in truncs:
            if locator_matches_heading(locator, tr["heading"]):
                truncated_hits.append(
                    {
                        "record_id": rid,
                        "evidence_locator": locator,
                        "truncated_heading": tr["heading"],
                        "show_section_hint": tr["hint"],
                    }
                )
    if truncated_hits:
        warnings.append(
            {
                "check": "truncated_section_citations",
                "severity": "warning",
                "details": truncated_hits,
                "message": (
                    f"{len(truncated_hits)} strong record(s) cite section(s) that were truncated in <id>.md; "
                    "verify against _fulltext_cache/<id>.full.md or run fetch_open_fulltext.py --show-section."
                ),
            }
        )

    report = {
        "project_dir": str(project),
        "batches_dir": str(out_dir),
        "status": "pass" if not warnings else "warning",
        "summary": {
            "keep_records": len(keep_ids),
            "extracted_records": len(ev_by_rid),
            "batches_audited": len(batch_stats),
            "warnings": len(warnings),
        },
        "batch_stats": batch_stats,
        "warnings": warnings,
    }
    drift_path = out_dir / "batch_drift_report.json"
    drift_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_verification_tool(project / "metadata.json", "plan_extract_batches.py")
    return report


def merge_batches(
    project: Path,
    *,
    strict_enums: bool = False,
    dry_run: bool = False,
    batches_dir: Path | None = None,
) -> tuple[int, dict[str, object]]:
    out_dir = batches_dir if batches_dir else (project / "_batches")
    plan_path = out_dir / "batch_plan.json"

    batch_files: list[tuple[str, Path]] = []
    if plan_path.is_file():
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        for b in plan.get("batches") or []:
            bid = str(b.get("batch_id") or "")
            opath = Path(str(b.get("output_json") or ""))
            if bid and opath:
                batch_files.append((bid, opath))
    else:
        for fp in sorted(out_dir.glob("batch_*_evidence.json")):
            bid = fp.name.replace("_evidence.json", "")
            batch_files.append((bid, fp))

    combined_records: list[dict[str, object]] = []
    batch_assignments: dict[str, list[str]] = {}
    missing_batch_files: list[str] = []
    parse_errors: list[str] = []

    for bid, fp in batch_files:
        if not fp.is_file():
            missing_batch_files.append(str(fp))
            continue
        try:
            recs = parse_input_records(fp.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError) as exc:
            parse_errors.append(f"{fp.name}: {exc}")
            continue
        rids_in_file: list[str] = []
        for rec in recs:
            rid = str(rec.get("record_id") or "").strip()
            if rid:
                rids_in_file.append(rid)
            combined_records.append(rec)
        batch_assignments[bid] = rids_in_file

    if parse_errors:
        return 1, {
            "status": "error",
            "errors": parse_errors,
            "missing_batch_files": missing_batch_files,
        }

    if not combined_records:
        return 1, {
            "status": "error",
            "errors": ["No batch evidence JSON records found to merge"],
            "missing_batch_files": missing_batch_files,
        }

    rc, upsert_report = upsert_table(
        project,
        table="evidence_table.csv",
        incoming=combined_records,
        mode="upsert",
        strict_enums=strict_enums,
        dry_run=dry_run,
    )
    drift_report = audit_batches(
        project,
        batches_dir=out_dir,
        batch_assignments=batch_assignments if batch_assignments else None,
    )
    payload = {
        "project_dir": str(project),
        "status": "ok" if rc == 0 else "error",
        "dry_run": dry_run,
        "batches_merged": len(batch_assignments),
        "missing_batch_files": missing_batch_files,
        "upsert_summary": upsert_report,
        "drift_audit": drift_report,
    }
    return rc, payload


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--plan", action="store_true", help="Map stage: split kept papers into balanced 3-5 paper batch briefs")
    mode_group.add_argument("--run-api", action="store_true", help="Layer-3 single-paper isolated (batch_size=1) HTTP API runner with SQLite crash-resume")
    mode_group.add_argument("--merge", action="store_true", help="Reduce stage: upsert batch_*_evidence.json into evidence_table.csv and run drift audit")
    mode_group.add_argument("--audit-only", action="store_true", help="Run the 5 cross-batch drift checks without writing CSV")

    parser.add_argument("--batch-size", type=int, default=4, help="Target papers per batch for --plan (default: 4)")
    parser.add_argument("--routes", default=None, help="Optional comma-separated locked technical_route keys for --plan")
    parser.add_argument(
        "--unextracted-only",
        action="store_true",
        help="With --plan, only include kept records lacking method/key_findings in evidence_table.csv",
    )
    parser.add_argument("--strict-enums", action="store_true", help="With --merge or --run-api, fail on invalid controlled-vocabulary enums or ungrounded metrics")
    parser.add_argument("--dry-run", action="store_true", help="With --merge, validate without modifying evidence_table.csv")
    parser.add_argument("--output-dir", default=None, help="Batch directory (default: <project_dir>/_batches)")
    parser.add_argument("--provider", choices=("auto", "openai", "gemini", "anthropic"), default="auto", help="With --run-api, wire protocol adapter (default: auto)")
    parser.add_argument("--model", default="", help="With --run-api, model identifier (or set EVIDENCE_LLM_MODEL)")
    parser.add_argument("--base-url", default="", help="With --run-api, override API base URL (defaults to OPENAI_BASE_URL / provider endpoint)")
    parser.add_argument("--api-key-env", default="", help="With --run-api, environment variable holding API key (default: OPENAI_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY)")
    parser.add_argument("--concurrency", type=int, default=4, help="With --run-api, concurrent single-paper workers (default: 4)")
    parser.add_argument("--max-papers", type=int, default=0, help="With --run-api, hard cap on uncached API calls (0 = unlimited)")
    parser.add_argument("--dry-run-cost", action="store_true", help="With --run-api, estimate SQLite cache hits and tokens with zero network calls")
    parser.add_argument("--max-chars-per-paper", type=int, default=48000, help="With --run-api, max UTF-8 chars per isolated single-paper prompt (default: 48000)")
    parser.add_argument("--timeout", type=float, default=90.0, help="With --run-api, per-request HTTP timeout in seconds (default: 90)")
    parser.add_argument("--reasoning-effort", choices=("", "low", "medium", "high", "xhigh"), default="", help="With --run-api, optional reasoning effort level for reasoning models (low|medium|high|xhigh)")
    parser.add_argument("--cache-db", default=None, help="With --run-api, custom SQLite checkpoint cache path (default: <batches_dir>/api_cache.sqlite3)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")
    batches_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (project / "_batches")

    if args.plan:
        plan = plan_batches(
            project,
            batch_size=args.batch_size,
            routes_arg=args.routes,
            unextracted_only=args.unextracted_only,
            batches_dir=batches_dir,
        )
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    if args.run_api:
        cache_db = Path(args.cache_db).expanduser().resolve() if args.cache_db else None
        rc, ledger = run_api_batches(
            project,
            batches_dir=batches_dir,
            provider=args.provider,
            model=args.model,
            base_url=args.base_url,
            api_key_env=args.api_key_env,
            concurrency=args.concurrency,
            max_papers=args.max_papers,
            dry_run_cost=args.dry_run_cost,
            max_chars_per_paper=args.max_chars_per_paper,
            timeout=args.timeout,
            reasoning_effort=args.reasoning_effort,
            cache_db_path=cache_db,
            strict_enums=args.strict_enums,
        )
        if rc == 0 and not args.dry_run_cost:
            record_verification_tool(project / "metadata.json", "plan_extract_batches.py:--run-api")
        print(json.dumps(ledger, ensure_ascii=False, indent=2))
        return rc

    if args.merge:
        rc, result = merge_batches(
            project,
            strict_enums=args.strict_enums,
            dry_run=args.dry_run,
            batches_dir=batches_dir,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return rc

    report = audit_batches(project, batches_dir=batches_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
