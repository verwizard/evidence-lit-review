#!/usr/bin/env python3
"""Deterministic numeric grounding verifier against cached paper full texts for evidence-lit-review."""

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

from atomic_io import atomic_write_json, read_csv_rows  # noqa: E402
from evidence_core.numeric_grounding import (  # noqa: E402
    CAND_NUM_RE,
    CITATION_BRACKET_RE,
    DELTA_CUE_RE,
    EN_LOCATOR_RE,
    EN_STRUCTURAL_INT_RE,
    FENCED_CODE_RE,
    GLUED_PCT_RE,
    HEX_HASH_RE,
    ID_TAG_RE,
    ISO_DATE_RE,
    LATEX_CITE_RE,
    MODEL_AND_BENCH_RE,
    P_VALUE_RE,
    RATIO_CUE_RE,
    RECORD_ID_RE,
    REF_HEADING_RE,
    REF_NUM_RE,
    REF_RANGE_RE,
    SENTENCE_SPLIT_RE,
    SKIP_DRAFT_SECTION_RE,
    SOURCE_NUM_RE,
    URL_DOI_ARXIV_RE,
    YEAR_RANGE_RE,
    YEAR_RE,
    ZH_LOCATOR_RE,
    ZH_STRUCTURAL_INT_RE,
    CandidateNumber,
    SourceNumberIndex,
    clean_latex_prose_for_grounding,
    extract_candidate_numbers,
    extract_numbers_from_raw_block,
    has_near_value,
    index_source_card,
    load_cache_index,
    mask_non_metric_noise,
    match_candidate_against_indices,
    parse_latex_cite_keys,
    parse_refs_from_text,
    unit_scale,
    verify_text_candidates,
)
from schema import record_verification_tool  # noqa: E402


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def verify_project(
    project: Path,
    *,
    cache_dir: Path | None = None,
    record_filter: set[str] | None = None,
) -> dict[str, object]:
    cdir = cache_dir if cache_dir else (project / "_fulltext_cache")
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    claims = read_csv_rows(project / "claim_registry.csv")
    draft_path = project / "review_draft.md"

    keep_ids = {cell(r, "record_id") for r in screening if cell(r, "final_decision") == "keep" and cell(r, "record_id")}
    if not keep_ids:
        keep_ids = {cell(r, "record_id") for r in evidence if cell(r, "record_id")}

    target_ids = sorted(keep_ids & record_filter) if record_filter else sorted(keep_ids)

    ref_to_rid: dict[int, str] = {}
    for row in ref_map:
        rid = cell(row, "record_id")
        m = REF_NUM_RE.search(cell(row, "ref_no"))
        if rid and m:
            ref_to_rid[int(m.group(1))] = rid
    for row in evidence:
        rid = cell(row, "record_id")
        m = REF_NUM_RE.search(cell(row, "ref_no"))
        if rid and m and int(m.group(1)) not in ref_to_rid:
            ref_to_rid[int(m.group(1))] = rid

    ev_by_rid = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}
    index_by_rid: dict[str, SourceNumberIndex | None] = {}
    record_reports: list[dict[str, object]] = []
    for rid in target_ids:
        src_idx = load_cache_index(cdir, rid)
        ev_strength = cell(ev_by_rid.get(rid, {}), "evidence_strength")
        status = "indexed" if src_idx is not None else "skipped_no_cache"
        if src_idx is not None and ev_strength == "strong" and src_idx.source_mode in {"arxiv_abstract", "doi_abstract"}:
            status = "skipped_abstract_only_cache"
            src_idx = None
        index_by_rid[rid] = src_idx
        record_reports.append(
            {
                "record_id": rid,
                "status": status,
                "cache_file": str(src_idx.cache_path) if src_idx is not None else "",
                "source_mode": src_idx.source_mode if src_idx is not None else "",
                "indexed_numbers": len(src_idx.values) if src_idx is not None else 0,
                "checked": 0,
                "grounded": 0,
                "ungrounded": 0,
            }
        )
    rec_report_map = {str(r["record_id"]): r for r in record_reports}

    tier_counts = {"exact": 0, "scaled_percent": 0, "rounded": 0, "derived_delta_or_ratio": 0}
    ungrounded_findings: list[dict[str, object]] = []
    surface_totals = {
        "evidence_table.csv": {"checked": 0, "grounded": 0, "ungrounded": 0},
        "claim_registry.csv": {"checked": 0, "grounded": 0, "ungrounded": 0},
        "review_draft.md": {"checked": 0, "grounded": 0, "ungrounded": 0},
    }

    # Surface 1: evidence_table.csv
    for rid in target_ids:
        src_idx = index_by_rid.get(rid)
        row = ev_by_rid.get(rid)
        if src_idx is None or row is None:
            continue
        for col in ("outcomes", "key_findings", "citable_claim"):
            text = cell(row, col)
            if not text:
                continue
            before_len = len(ungrounded_findings)
            chk, grd = verify_text_candidates(
                text,
                [src_idx],
                surface="evidence_table.csv",
                location=f"{rid}.{col}",
                record_ids=[rid],
                tier_counts=tier_counts,
                ungrounded_out=ungrounded_findings,
            )
            ung = len(ungrounded_findings) - before_len
            surface_totals["evidence_table.csv"]["checked"] += chk
            surface_totals["evidence_table.csv"]["grounded"] += grd
            surface_totals["evidence_table.csv"]["ungrounded"] += ung
            rec_report_map[rid]["checked"] = int(rec_report_map[rid]["checked"]) + chk
            rec_report_map[rid]["grounded"] = int(rec_report_map[rid]["grounded"]) + grd
            rec_report_map[rid]["ungrounded"] = int(rec_report_map[rid]["ungrounded"]) + ung

    # Surface 2: claim_registry.csv
    for row in claims:
        cid = cell(row, "claim_id") or "claim"
        if cell(row, "claim_type").lower() == "coverage":
            continue
        claim_text = cell(row, "claim")
        if not claim_text:
            continue
        refs = (
            parse_refs_from_text(cell(row, "supporting_refs"))
            | parse_refs_from_text(cell(row, "contradicting_refs"))
            | parse_refs_from_text(claim_text)
        )
        cited_rids = sorted({ref_to_rid[r] for r in refs if r in ref_to_rid})
        if record_filter:
            cited_rids = [r for r in cited_rids if r in record_filter]
        avail_indices = [index_by_rid[r] for r in cited_rids if index_by_rid.get(r) is not None]
        if not avail_indices or len(avail_indices) < len(cited_rids):
            continue
        before_len = len(ungrounded_findings)
        chk, grd = verify_text_candidates(
            claim_text,
            avail_indices,
            surface="claim_registry.csv",
            location=f"{cid}.claim",
            record_ids=cited_rids,
            tier_counts=tier_counts,
            ungrounded_out=ungrounded_findings,
        )
        ung = len(ungrounded_findings) - before_len
        surface_totals["claim_registry.csv"]["checked"] += chk
        surface_totals["claim_registry.csv"]["grounded"] += grd
        surface_totals["claim_registry.csv"]["ungrounded"] += ung

    # Surface 3: review_draft.md
    if draft_path.is_file():
        draft_raw = draft_path.read_text(encoding="utf-8", errors="replace")
        ref_cut = REF_HEADING_RE.search(draft_raw)
        prose = draft_raw[: ref_cut.start()] if ref_cut else draft_raw
        prose = FENCED_CODE_RE.sub("", prose)

        sec_blocks = re.split(r"(?m)^(?=##\s+)", prose)
        for sec_idx, block in enumerate(sec_blocks, start=1):
            lines = block.splitlines()
            if not lines:
                continue
            heading = lines[0].lstrip("#").strip() if lines[0].startswith("##") else "Intro"
            if SKIP_DRAFT_SECTION_RE.search(heading):
                continue
            sec_body = "\n".join(lines[1:]) if lines[0].startswith("##") else block
            for para_idx, para in enumerate(re.split(r"\n\s*\n", sec_body), start=1):
                para_clean = para.strip()
                if not para_clean or para_clean.startswith("#") or para_clean.startswith("|"):
                    continue
                para_refs = parse_refs_from_text(para_clean)
                if not para_refs:
                    continue
                para_rids = sorted({ref_to_rid[r] for r in para_refs if r in ref_to_rid})
                for sent_idx, sent in enumerate(SENTENCE_SPLIT_RE.split(para_clean), start=1):
                    sent = sent.strip()
                    if not sent:
                        continue
                    sent_refs = parse_refs_from_text(sent)
                    if not sent_refs:
                        continue
                    sent_rids = sorted({ref_to_rid[r] for r in sent_refs if r in ref_to_rid})
                    if record_filter:
                        sent_rids = [r for r in sent_rids if r in record_filter]
                    if not sent_rids:
                        continue
                    use_rids = sorted(set(sent_rids) | (set(para_rids) if not record_filter else set()))
                    if any(index_by_rid.get(r) is None for r in use_rids):
                        if any(index_by_rid.get(r) is None for r in sent_rids):
                            continue
                        use_rids = sent_rids
                    avail_indices = [index_by_rid[r] for r in use_rids if index_by_rid.get(r) is not None]
                    if not avail_indices:
                        continue
                    before_len = len(ungrounded_findings)
                    chk, grd = verify_text_candidates(
                        sent,
                        avail_indices,
                        surface="review_draft.md",
                        location=f"{heading} (para {para_idx}, sent {sent_idx})",
                        record_ids=sent_rids,
                        tier_counts=tier_counts,
                        ungrounded_out=ungrounded_findings,
                    )
                    ung = len(ungrounded_findings) - before_len
                    surface_totals["review_draft.md"]["checked"] += chk
                    surface_totals["review_draft.md"]["grounded"] += grd
                    surface_totals["review_draft.md"]["ungrounded"] += ung

    total_checked = sum(v["checked"] for v in surface_totals.values())
    total_grounded = sum(v["grounded"] for v in surface_totals.values())
    total_ungrounded = len(ungrounded_findings)
    records_with_cache = sum(1 for r in record_reports if r["status"] == "indexed")

    return {
        "project_dir": str(project),
        "cache_dir": str(cdir),
        "status": "pass" if total_ungrounded == 0 else "warning",
        "summary": {
            "records_targeted": len(target_ids),
            "records_with_cache": records_with_cache,
            "records_skipped_no_cache": len(target_ids) - records_with_cache,
            "total_numbers_checked": total_checked,
            "grounded": total_grounded,
            "grounded_rate": round(total_grounded / total_checked, 4) if total_checked else 1.0,
            "grounded_by_tier": tier_counts,
            "ungrounded": total_ungrounded,
            "ungrounded_by_surface": {k: v["ungrounded"] for k, v in surface_totals.items()},
            "surface_totals": surface_totals,
        },
        "records": record_reports,
        "ungrounded_findings": ungrounded_findings,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument("--cache-dir", default=None, help="Full-text cache directory (default: <project_dir>/_fulltext_cache)")
    parser.add_argument("--records", default=None, help="Optional comma-separated record_ids to check (e.g. R01,R02)")
    parser.add_argument("--output", default=None, help="Output report path (default: <project_dir>/numeric_grounding_report.json)")
    parser.add_argument(
        "--fail-on-ungrounded",
        action="store_true",
        help="Return exit code 1 if any ungrounded numbers are detected (default returns 0 with warning status)",
    )
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    cache_dir = Path(args.cache_dir).expanduser().resolve() if args.cache_dir else (project / "_fulltext_cache")
    rec_filter = {tok.strip() for tok in (args.records or "").split(",") if tok.strip()} or None

    report = verify_project(project, cache_dir=cache_dir, record_filter=rec_filter)
    out_path = Path(args.output).expanduser().resolve() if args.output else (project / "numeric_grounding_report.json")
    atomic_write_json(
        out_path,
        report,
        project_dir=project if out_path.parent == project else None,
        caller="verify_numeric_grounding.py",
    )
    record_verification_tool(project / "metadata.json", "verify_numeric_grounding.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.fail_on_ungrounded and report["summary"]["ungrounded"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
