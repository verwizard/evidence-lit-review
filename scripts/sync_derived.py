#!/usr/bin/env python3
"""Deterministically synchronize derived files and counts in an evidence-lit-review project."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import (
        atomic_write_csv,
        atomic_write_json,
        atomic_write_text,
        read_csv_rows,
        read_text_with_fallback,
    )
    from schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        extract_arxiv_and_openreview,
        extract_cstr_id,
        fold_doi,
        match_ccf_conference_tier,
        record_verification_tool,
        write_project_datapackage,
    )
except ImportError:  # pragma: no cover - supports python -m scripts.sync_derived
    from .atomic_io import (
        atomic_write_csv,
        atomic_write_json,
        atomic_write_text,
        read_csv_rows,
        read_text_with_fallback,
    )
    from .schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        extract_arxiv_and_openreview,
        extract_cstr_id,
        fold_doi,
        match_ccf_conference_tier,
        record_verification_tool,
        write_project_datapackage,
    )

REF_HEADING_RE = re.compile(r"^(##\s+(?:参考文献|References)\s*)$", re.MULTILINE)
NEXT_H2_RE = re.compile(r"^##\s+\S", re.MULTILINE)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BIB_ENTRY_START_RE = re.compile(r"@([A-Za-z]+)\s*([\{\(])")
INSTITUTION_ACRONYMS = {
    "WHO", "UNESCO", "IEEE", "ACM", "NASA", "NIST", "ISO", "IEC", "ITU", "W3C", "DARPA", "NIH", "CDC", "FAO", "OECD",
}
ORG_NAME_RE = re.compile(
    r"\b(?:committee|institute|organization|organisation|association|consortium|foundation|group|team|lab|university|collaboration)\b"
    r"|委员会|研究所|学会|协会|实验室|大学|团队|组织",
    re.IGNORECASE,
)


def cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def write_csv_rows(
    path: Path,
    fieldnames: list[str],
    rows: list[dict[str, object]],
    *,
    project_dir: Path | None = None,
) -> None:
    atomic_write_csv(path, fieldnames, rows, project_dir=project_dir, caller="sync_derived.py")


def parse_ref_num(ref_no: str) -> int | None:
    match = re.fullmatch(r"\[(\d+)\]", (ref_no or "").strip())
    return int(match.group(1)) if match else None


def assign_missing_ref_nos(evidence: list[dict[str, str]]) -> bool:
    """Assign sequential [N] numbers to any evidence rows missing ref_no."""
    used = {num for row in evidence if (num := parse_ref_num(cell(row, "ref_no"))) is not None}
    next_num = (max(used) + 1) if used else 1
    changed = False
    for row in evidence:
        if not cell(row, "ref_no"):
            while next_num in used:
                next_num += 1
            row["ref_no"] = f"[{next_num}]"
            used.add(next_num)
            next_num += 1
            changed = True
    return changed


def build_reference_map(
    screening: list[dict[str, str]],
    evidence: list[dict[str, str]],
) -> list[dict[str, str]]:
    screening_by_id = {cell(row, "record_id"): row for row in screening if cell(row, "record_id")}
    keep_ids = {rec_id for rec_id, row in screening_by_id.items() if cell(row, "final_decision") == "keep"}
    mapped: list[tuple[tuple[int, str], dict[str, str]]] = []
    for ev in evidence:
        rec_id = cell(ev, "record_id")
        if not rec_id or (screening_by_id and rec_id not in keep_ids):
            continue
        sc = screening_by_id.get(rec_id, {})
        ref_no = cell(ev, "ref_no")
        num = parse_ref_num(ref_no)
        sort_key = (num if num is not None else 10**9, rec_id)
        version_rel = cell(sc, "version_relation") or "independent"
        mapped.append(
            (
                sort_key,
                {
                    "ref_no": ref_no,
                    "record_id": rec_id,
                    "study_id": cell(sc, "study_id"),
                    "cite_key": cell(ev, "cite_key"),
                    "title": cell(sc, "title"),
                    "authors": cell(sc, "authors"),
                    "year": cell(sc, "year"),
                    "venue": cell(sc, "venue"),
                    "doi": cell(sc, "doi"),
                    "arxiv_id": cell(sc, "arxiv_id"),
                    "openreview_id": cell(sc, "openreview_id"),
                    "version_relation": version_rel,
                    "evidence_strength": cell(ev, "evidence_strength"),
                    "methodological_quality": cell(ev, "methodological_quality"),
                    "source_url": cell(sc, "source_url"),
                },
            )
        )
    mapped.sort(key=lambda item: item[0])
    return [item[1] for item in mapped]


def infer_venue_type(doc_type: str, venue: str) -> str:
    dt = (doc_type or "").lower()
    v = (venue or "").lower()
    if "workshop" in dt or "workshop" in v:
        return "workshop"
    if "journal" in dt or "proceedings of the acm on " in v or "proceedings of the ieee" in v:
        return "journal"
    if "conference" in dt or "proceeding" in v:
        return "conference"
    if "preprint" in dt or v == "arxiv":
        return "preprint"
    if "book" in dt or "chapter" in dt:
        return "book_chapter"
    return "journal"


def sync_bibliometrics_rows(
    screening: list[dict[str, str]],
    reference_map: list[dict[str, str]],
    existing_bib: list[dict[str, str]],
) -> list[dict[str, str]]:
    sc_by_id = {cell(r, "record_id"): r for r in screening if cell(r, "record_id")}
    prev_by_id = {cell(r, "record_id"): r for r in existing_bib if cell(r, "record_id")}
    synced: list[dict[str, str]] = []
    for rm in reference_map:
        rid = cell(rm, "record_id")
        if not rid:
            continue
        sc = sc_by_id.get(rid, {})
        prev = prev_by_id.get(rid, {})
        row = {f: cell(prev, f) for f in CSV_SCHEMAS["bibliometrics.csv"]}
        row["record_id"] = rid
        row["ref_no"] = cell(rm, "ref_no") or row["ref_no"]
        venue = row["venue"] or cell(sc, "venue")
        row["venue"] = venue
        vtype = row["venue_type"] or infer_venue_type(cell(sc, "document_type"), venue)
        row["venue_type"] = vtype
        if not row["conference_tier"]:
            tier, tier_src = match_ccf_conference_tier(venue, vtype)
            if tier:
                row["conference_tier"] = tier
                row["conference_tier_source"] = tier_src
        has_any_metric = any(
            bool(row[k])
            for k in ("journal_impact_factor", "cas_quartile", "conference_tier", "citation_count")
        )
        if not row["bibliometric_status"] or (row["bibliometric_status"] == "not_verified" and has_any_metric):
            row["bibliometric_status"] = "partial" if has_any_metric else "not_verified"
        synced.append(row)
    return synced


def format_share(n_keep: int, total_keep: int) -> str:
    if total_keep <= 0:
        return "0.000"
    return f"{n_keep / total_keep:.3f}"


def build_coverage_audit(
    screening: list[dict[str, str]],
    evidence: list[dict[str, str]],
    metadata: dict,
) -> list[dict[str, object]]:
    if not screening:
        return []

    ev_by_id = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}
    keep_rows = [r for r in screening if cell(r, "final_decision") == "keep"]
    total_keep = len(keep_rows)

    start_year = metadata.get("start_year")
    end_year = metadata.get("end_year")
    cutoff_date = metadata.get("cutoff_date", "")
    final_year_complete = metadata.get("final_year_complete", True)

    audit_rows: list[dict[str, object]] = []

    # 1. publication_year across all screening candidates
    years = sorted({cell(r, "year") or "unknown" for r in screening})
    for yr in years:
        bucket = [r for r in screening if (cell(r, "year") or "unknown") == yr]
        kept = [r for r in bucket if cell(r, "final_decision") == "keep"]
        n_strong = sum(1 for r in kept if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "strong")
        n_partial = sum(1 for r in kept if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "partial")
        flag = ""
        notes = ""
        if yr.isdigit():
            yr_int = int(yr)
            if isinstance(start_year, int) and isinstance(end_year, int) and (yr_int < start_year or yr_int > end_year):
                flag = "outside_window"
                notes = f"Outside target window ({start_year}–{end_year})."
            elif isinstance(end_year, int) and yr_int == end_year and not final_year_complete:
                flag = "incomplete_year"
                notes = f"{yr} incomplete at cutoff {cutoff_date}." if cutoff_date else f"{yr} incomplete year."
        audit_rows.append(
            {
                "dimension": "publication_year",
                "value": yr,
                "n_records": len(bucket),
                "n_keep": len(kept),
                "n_strong": n_strong,
                "n_partial": n_partial,
                "share_keep": format_share(len(kept), total_keep),
                "flag": flag,
                "notes": notes,
            }
        )

    # 2. venue across all screening candidates (collapse singleton venues when >6 distinct venues)
    venue_counts = Counter(cell(r, "venue") or "unknown" for r in screening)
    collapse_singletons = len(venue_counts) > 6
    major_venues = sorted(
        [v for v, cnt in venue_counts.items() if not (collapse_singletons and cnt == 1)],
        key=lambda v: (-venue_counts[v], v),
    )
    venue_buckets: list[tuple[str, list[dict[str, str]]]] = [
        (v, [r for r in screening if (cell(r, "venue") or "unknown") == v]) for v in major_venues
    ]
    if collapse_singletons:
        singleton_rows = [r for r in screening if venue_counts[cell(r, "venue") or "unknown"] == 1]
        if singleton_rows:
            venue_buckets.append(("other venues", singleton_rows))

    for venue_label, bucket in venue_buckets:
        kept = [r for r in bucket if cell(r, "final_decision") == "keep"]
        n_strong = sum(1 for r in kept if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "strong")
        n_partial = sum(1 for r in kept if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "partial")
        share = (len(kept) / total_keep) if total_keep > 0 else 0.0
        flag = ""
        notes = ""
        if venue_label != "other venues" and len(kept) >= 3 and share >= 0.25:
            flag = "venue_concentration"
            notes = "Single-venue concentration >= 25% of kept studies."
        audit_rows.append(
            {
                "dimension": "venue",
                "value": venue_label,
                "n_records": len(bucket),
                "n_keep": len(kept),
                "n_strong": n_strong,
                "n_partial": n_partial,
                "share_keep": format_share(len(kept), total_keep),
                "flag": flag,
                "notes": notes,
            }
        )

    # 3. evidence_strength across kept studies
    total_strong = sum(1 for r in keep_rows if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "strong")
    total_partial = sum(1 for r in keep_rows if cell(ev_by_id.get(cell(r, "record_id"), {}), "evidence_strength") == "partial")
    audit_rows.append(
        {
            "dimension": "evidence_strength",
            "value": "strong",
            "n_records": total_strong,
            "n_keep": total_strong,
            "n_strong": total_strong,
            "n_partial": 0,
            "share_keep": format_share(total_strong, total_keep),
            "flag": "",
            "notes": "",
        }
    )
    partial_share = (total_partial / total_keep) if total_keep > 0 else 0.0
    audit_rows.append(
        {
            "dimension": "evidence_strength",
            "value": "partial",
            "n_records": total_partial,
            "n_keep": total_partial,
            "n_strong": 0,
            "n_partial": total_partial,
            "share_keep": format_share(total_partial, total_keep),
            "flag": "partial_heavy" if partial_share > 0.50 else "",
            "notes": "Over 50% of kept studies rely on bounded partial evidence." if partial_share > 0.50 else "",
        }
    )
    return audit_rows


def _format_gbt_author(author: str, *, profile: str) -> str:
    raw = re.sub(r"\s+", " ", (author or "").strip())
    if not raw:
        return ""
    if CJK_RE.search(raw):
        return raw
    if raw.upper() in INSTITUTION_ACRONYMS or ORG_NAME_RE.search(raw):
        return raw
    if "," in raw:
        surname, given = [p.strip() for p in raw.split(",", 1)]
    else:
        parts = raw.split()
        if len(parts) == 1:
            surname, given = parts[0], ""
        else:
            surname, given = parts[-1], " ".join(parts[:-1])
    if profile == "2015":
        surname_fmt = surname.upper()
    else:
        # GB/T 7714-2025: foreign surnames revert to Title Case (preserving mixed case like McDonald)
        if surname.isupper() or surname.islower():
            surname_fmt = "-".join(seg[:1].upper() + seg[1:].lower() for seg in surname.split("-") if seg)
        else:
            surname_fmt = surname
    initials: list[str] = []
    for tok in re.split(r"[\s.\-]+", given):
        cleaned = re.sub(r"[^A-Za-z]", "", tok)
        if cleaned:
            initials.append(cleaned[0].upper())
    return f"{surname_fmt} {' '.join(initials)}".strip() if initials else surname_fmt


def _format_gbt_authors_list(authors_raw: str, *, profile: str) -> str:
    authors = _split_authors(authors_raw)
    if not authors:
        return "Unknown"
    has_cjk = any(CJK_RE.search(a) for a in authors)
    shown = [_format_gbt_author(a, profile=profile) for a in authors[:3]]
    joined = ", ".join(a for a in shown if a)
    if len(authors) > 3:
        joined += ", 等" if has_cjk else ", et al"
    return joined


def _infer_gbt_type_and_online(
    doc_type: str,
    venue_type: str,
    venue: str,
    doi: str,
    arxiv_id: str,
    openreview_id: str,
    url: str,
    cstr_id: str,
    *,
    profile: str,
) -> tuple[str, bool]:
    doc_low = (doc_type or "").lower()
    vt_low = (venue_type or "").lower()
    venue_low = (venue or "").lower()
    combined = f"{doc_low} {vt_low} {venue_low}"
    if "dataset" in combined or "数据集" in combined:
        base_code = "DS" if profile == "2025" else "EB"
    elif "thesis" in combined or "dissertation" in combined or "学位论文" in combined or "博士" in combined or "硕士" in combined:
        base_code = "D"
    elif "preprint" in doc_low or "preprint" in vt_low:
        base_code = "PP" if profile == "2025" else "EB"
    elif "conference" in combined or "workshop" in combined or "proceeding" in combined or "会议" in combined:
        base_code = "C"
    elif "book" in combined or "chapter" in combined or "monograph" in combined or "专著" in combined:
        base_code = "M"
    elif "journal" in combined or "article" in combined or "期刊" in combined:
        base_code = "J"
    elif arxiv_id or "arxiv" in venue_low or "chinaxiv" in venue_low or "preprint" in venue_low:
        base_code = "PP" if profile == "2025" else "EB"
    elif venue:
        base_code = "J"
    else:
        base_code = "EB"

    is_online = bool(url or arxiv_id or openreview_id or cstr_id or base_code in {"PP", "DS", "EB"})
    type_tag = f"{base_code}/OL" if is_online else base_code
    return type_tag, is_online


def format_gbt7714_entry(
    row: dict[str, str],
    *,
    screening_row: dict[str, str] | None = None,
    bib_row: dict[str, str] | None = None,
    profile: str = "2025",
) -> str:
    sc = screening_row or {}
    bm = bib_row or {}
    ref_no = cell(row, "ref_no")
    authors_fmt = _format_gbt_authors_list(cell(row, "authors"), profile=profile)
    year = cell(row, "year") or "n.d."
    title = cell(row, "title") or "Untitled"
    venue = cell(row, "venue")
    raw_doi = cell(row, "doi")
    cstr_id = extract_cstr_id(raw_doi, cell(row, "source_url"))
    doi = "" if raw_doi.lower().startswith("cstr:") else _normalize_doi(raw_doi)
    arxiv_id = cell(row, "arxiv_id")
    openreview_id = cell(row, "openreview_id")
    url = cell(row, "source_url")
    retrieval_date = cell(sc, "retrieval_date")
    strength = cell(row, "evidence_strength")

    type_tag, is_online = _infer_gbt_type_and_online(
        cell(sc, "document_type"),
        cell(bm, "venue_type"),
        venue,
        doi,
        arxiv_id,
        openreview_id,
        url,
        cstr_id,
        profile=profile,
    )

    if is_online and not url:
        if arxiv_id:
            url = f"https://arxiv.org/abs/{arxiv_id}"
        elif openreview_id:
            url = f"https://openreview.net/forum?id={openreview_id}"
        elif cstr_id:
            url = f"https://www.cstr.cn/{cstr_id}"
        elif doi:
            url = f"https://doi.org/{doi}"

    venue_label = venue
    if not venue_label and arxiv_id:
        venue_label = f"arXiv:{arxiv_id}"
    pub_segment = f"{venue_label}, {year}" if venue_label else year
    # GB/T 7714-2025: citation date [YYYY-MM-DD] is mandatory for /OL online resources and prohibited on print sources
    if is_online and retrieval_date:
        pub_segment += f"[{retrieval_date}]"

    tail_parts: list[str] = []
    if is_online and url:
        doi_norm_url = f"https://doi.org/{doi}".lower() if doi else ""
        if not (doi_norm_url and url.rstrip("/").lower() == doi_norm_url.rstrip("/")):
            tail_parts.append(url)
    if doi:
        tail_parts.append(f"DOI:{doi}")
    elif arxiv_id and "arxiv" not in (venue_label or "").lower():
        tail_parts.append(f"arXiv:{arxiv_id}")
    if cstr_id:
        tail_parts.append(f"CSTR:{cstr_id}")

    entry = f"{ref_no} {authors_fmt}. {title}[{type_tag}]. {pub_segment}."
    if tail_parts:
        entry += " " + ". ".join(tail_parts) + "."
    if strength == "partial":
        entry += " [partial evidence]"
    return entry


def format_reference_entry(
    row: dict[str, str],
    *,
    bib_style: str = "apa",
    screening_row: dict[str, str] | None = None,
    bib_row: dict[str, str] | None = None,
) -> str:
    if bib_style == "gbt7714-2025":
        return format_gbt7714_entry(row, screening_row=screening_row, bib_row=bib_row, profile="2025")
    if bib_style == "gbt7714-2015":
        return format_gbt7714_entry(row, screening_row=screening_row, bib_row=bib_row, profile="2015")

    ref_no = cell(row, "ref_no")
    authors = cell(row, "authors") or "Unknown authors"
    year = cell(row, "year") or "n.d."
    title = cell(row, "title") or "Untitled"
    venue = cell(row, "venue")
    raw_doi = cell(row, "doi")
    cstr_id = extract_cstr_id(raw_doi, cell(row, "source_url"))
    doi = "" if raw_doi.lower().startswith("cstr:") else raw_doi
    arxiv_id = cell(row, "arxiv_id")
    openreview_id = cell(row, "openreview_id")
    url = cell(row, "source_url")
    strength = cell(row, "evidence_strength")

    parts = [f"{ref_no} {authors} ({year}). {title}."]
    if venue:
        parts.append(f"*{venue}*.")
    if doi:
        clean_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
        parts.append(f"DOI: https://doi.org/{clean_doi}")
    elif cstr_id:
        parts.append(f"CSTR: {cstr_id}")
    elif arxiv_id:
        parts.append(f"arXiv:{arxiv_id} ({url or f'https://arxiv.org/abs/{arxiv_id}'})")
    elif url:
        parts.append(f"URL: {url}")
    elif openreview_id:
        parts.append(f"URL: https://openreview.net/forum?id={openreview_id}")
    if strength == "partial":
        parts.append("[partial evidence]")
    return " ".join(parts)


def resolve_bib_style(bib_style: str, draft_text: str) -> str:
    if bib_style in {"gbt7714-2025", "gbt7714-2015", "apa"}:
        return bib_style
    return "gbt7714-2025" if CJK_RE.search(draft_text or "") else "apa"


def sync_draft_references(
    draft_text: str,
    reference_map: list[dict[str, str]],
    *,
    screening: list[dict[str, str]] | None = None,
    bibliometrics: list[dict[str, str]] | None = None,
    bib_style: str = "auto",
) -> str:
    if not reference_map:
        return draft_text

    resolved_style = resolve_bib_style(bib_style, draft_text)
    sc_by_id = {cell(r, "record_id"): r for r in (screening or []) if cell(r, "record_id")}
    bm_by_id = {cell(r, "record_id"): r for r in (bibliometrics or []) if cell(r, "record_id")}

    entries_block = "\n".join(
        format_reference_entry(
            row,
            bib_style=resolved_style,
            screening_row=sc_by_id.get(cell(row, "record_id")),
            bib_row=bm_by_id.get(cell(row, "record_id")),
        )
        for row in reference_map
    )
    match = REF_HEADING_RE.search(draft_text)
    if match:
        heading = match.group(1).strip()
        after_heading = draft_text[match.end() :]
        next_h2 = NEXT_H2_RE.search(after_heading)
        replacement = f"{heading}\n\n{entries_block}\n"
        if next_h2:
            return draft_text[: match.start()] + replacement + "\n" + after_heading[next_h2.start() :]
        return draft_text[: match.start()] + replacement

    heading = "## 参考文献" if CJK_RE.search(draft_text) else "## References"
    trimmed = draft_text.rstrip()
    return f"{trimmed}\n\n{heading}\n\n{entries_block}\n"


def _normalize_doi(doi: str) -> str:
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE)


def _normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (title or "").lower())


def _bibtex_escape(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _split_authors(authors_raw: str) -> list[str]:
    if not authors_raw:
        return []
    if ";" in authors_raw:
        return [a.strip() for a in authors_raw.split(";") if a.strip()]
    return [a.strip() for a in re.split(r"\s+and\s+", authors_raw) if a.strip()]


def _make_cite_key(row: dict[str, str], used_keys: set[str]) -> str:
    raw = re.sub(r"[^A-Za-z0-9_:\-]", "", cell(row, "cite_key"))
    if not raw:
        authors = _split_authors(cell(row, "authors"))
        first_token = "ref"
        if authors:
            first_author = authors[0]
            surname = first_author.split(",", 1)[0] if "," in first_author else first_author.split()[-1]
            cleaned = re.sub(r"[^A-Za-z0-9]", "", surname).lower()
            if cleaned:
                first_token = cleaned
        year = cell(row, "year") or "nd"
        rec_id = re.sub(r"[^A-Za-z0-9]", "", cell(row, "record_id")).lower()
        raw = f"{first_token}{year}_{rec_id}" if rec_id else f"{first_token}{year}"
    candidate = raw
    suffix = 2
    while candidate in used_keys:
        candidate = f"{raw}_{suffix}"
        suffix += 1
    used_keys.add(candidate)
    return candidate


def _infer_entry_types(doc_type: str, venue_type: str) -> tuple[str, str, str]:
    """Return (bibtex_type, bibtex_venue_field, csl_type)."""
    combined = f"{doc_type} {venue_type}".lower()
    if "thesis" in combined or "dissertation" in combined or "学位论文" in combined or "博士" in combined or "硕士" in combined:
        btype = "phdthesis" if ("phd" in combined or "doctoral" in combined or "博士" in combined) else "mastersthesis"
        return btype, "school", "thesis"
    if "dataset" in combined or "数据集" in combined:
        return "misc", "howpublished", "dataset"
    if "conference" in combined or "workshop" in combined or "proceeding" in combined:
        return "inproceedings", "booktitle", "paper-conference"
    if "book" in combined or "chapter" in combined:
        return "incollection", "booktitle", "chapter"
    if "preprint" in combined or "arxiv" in combined or "chinaxiv" in combined:
        return "misc", "howpublished", "article"
    return "article", "journal", "article-journal"


def build_bibtex_and_csl(
    reference_map: list[dict[str, str]],
    screening: list[dict[str, str]],
    bibliometrics: list[dict[str, str]],
) -> tuple[str, list[dict[str, object]]]:
    sc_by_id = {cell(r, "record_id"): r for r in screening if cell(r, "record_id")}
    bib_by_id = {cell(r, "record_id"): r for r in bibliometrics if cell(r, "record_id")}
    used_keys: set[str] = set()
    bib_blocks: list[str] = []
    csl_items: list[dict[str, object]] = []

    for row in reference_map:
        rec_id = cell(row, "record_id")
        sc = sc_by_id.get(rec_id, {})
        bm = bib_by_id.get(rec_id, {})
        cite_key = _make_cite_key(row, used_keys)
        bib_type, venue_field, csl_type = _infer_entry_types(cell(sc, "document_type"), cell(bm, "venue_type"))

        authors_list = _split_authors(cell(row, "authors"))
        title = cell(row, "title") or "Untitled"
        year = cell(row, "year")
        venue = cell(row, "venue")
        doi = _normalize_doi(cell(row, "doi"))
        arxiv_id = cell(row, "arxiv_id")
        openreview_id = cell(row, "openreview_id")
        url = cell(row, "source_url")
        if not url and openreview_id:
            url = f"https://openreview.net/forum?id={openreview_id}"
        elif not url and arxiv_id:
            url = f"https://arxiv.org/abs/{arxiv_id}"
        strength = cell(row, "evidence_strength")

        fields: list[tuple[str, str]] = []
        if authors_list:
            fields.append(("author", " and ".join(authors_list)))
        fields.append(("title", f"{{{title}}}"))
        if venue:
            fields.append((venue_field, venue))
        if year:
            fields.append(("year", year))
        if doi:
            fields.append(("doi", doi))
        if arxiv_id:
            fields.append(("eprint", arxiv_id))
            fields.append(("archivePrefix", "arXiv"))
        if url:
            fields.append(("url", url))
        if strength == "partial":
            fields.append(("note", "partial evidence"))

        body_lines = [f"  {k} = {{{v}}}" for k, v in fields]
        bib_blocks.append(f"@{bib_type}{{{cite_key},\n" + ",\n".join(body_lines) + "\n}")

        csl_authors: list[dict[str, str]] = []
        for author_name in authors_list:
            if "," in author_name:
                fam, giv = [p.strip() for p in author_name.split(",", 1)]
                csl_authors.append({"family": fam, "given": giv} if giv else {"family": fam})
            else:
                parts = author_name.split()
                if len(parts) >= 2:
                    csl_authors.append({"given": " ".join(parts[:-1]), "family": parts[-1]})
                else:
                    csl_authors.append({"literal": author_name})

        csl_item: dict[str, object] = {
            "id": cite_key,
            "type": csl_type,
            "title": title,
        }
        if csl_authors:
            csl_item["author"] = csl_authors
        if year.isdigit():
            csl_item["issued"] = {"date-parts": [[int(year)]]}
        if venue:
            csl_item["container-title"] = venue
        if doi:
            csl_item["DOI"] = doi
        if url:
            csl_item["URL"] = url
        if strength == "partial":
            csl_item["note"] = "partial evidence"
        csl_items.append(csl_item)

    bib_text = ("\n\n".join(bib_blocks) + "\n") if bib_blocks else ""
    return bib_text, csl_items


def _strip_bib_braces(val: str) -> str:
    s = val.strip()
    while len(s) >= 2 and ((s[0] == "{" and s[-1] == "}") or (s[0] == '"' and s[-1] == '"')):
        s = s[1:-1].strip()
    return re.sub(r"\s+", " ", s.replace("{", "").replace("}", "")).strip()


def parse_bibtex_entries(text: str) -> list[dict[str, str]]:
    """Parse standard BibTeX entries using a stdlib-only balanced-brace scanner."""
    entries: list[dict[str, str]] = []
    pos = 0
    length = len(text)
    while pos < length:
        match = BIB_ENTRY_START_RE.search(text, pos)
        if not match:
            break
        entry_type = match.group(1).lower()
        open_ch = match.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_idx = match.end()
        depth = 1
        idx = start_idx
        while idx < length and depth > 0:
            ch = text[idx]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
            idx += 1
        pos = idx
        if entry_type in {"comment", "preamble", "string"}:
            continue
        raw_body = text[start_idx : idx - 1].strip()
        comma_idx = raw_body.find(",")
        if comma_idx == -1:
            continue
        cite_key = raw_body[:comma_idx].strip()
        fields_str = raw_body[comma_idx + 1 :]
        record: dict[str, str] = {"_type": entry_type, "_key": cite_key}

        # Parse key = value pairs with balanced braces/quotes
        f_pos = 0
        f_len = len(fields_str)
        while f_pos < f_len:
            while f_pos < f_len and fields_str[f_pos] in " \t\r\n,":
                f_pos += 1
            if f_pos >= f_len:
                break
            eq_idx = fields_str.find("=", f_pos)
            if eq_idx == -1:
                break
            field_name = fields_str[f_pos:eq_idx].strip().lower()
            v_pos = eq_idx + 1
            while v_pos < f_len and fields_str[v_pos] in " \t\r\n":
                v_pos += 1
            if v_pos >= f_len:
                break
            if fields_str[v_pos] == "{":
                b_depth = 1
                v_end = v_pos + 1
                while v_end < f_len and b_depth > 0:
                    if fields_str[v_end] == "{":
                        b_depth += 1
                    elif fields_str[v_end] == "}":
                        b_depth -= 1
                    v_end += 1
                raw_val = fields_str[v_pos:v_end]
                f_pos = v_end
            elif fields_str[v_pos] == '"':
                v_end = v_pos + 1
                while v_end < f_len:
                    if fields_str[v_end] == '"' and fields_str[v_end - 1] != "\\":
                        v_end += 1
                        break
                    v_end += 1
                raw_val = fields_str[v_pos:v_end]
                f_pos = v_end
            else:
                comma_end = fields_str.find(",", v_pos)
                v_end = f_len if comma_end == -1 else comma_end
                raw_val = fields_str[v_pos:v_end]
                f_pos = v_end
            if field_name:
                record[field_name] = _strip_bib_braces(raw_val)
        entries.append(record)
    return entries


def _base_arxiv(arxiv_id: str) -> str:
    cleaned = re.sub(r"^arxiv:", "", (arxiv_id or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"v\d+$", "", cleaned, flags=re.IGNORECASE).lower()


def import_bibtex_seeds(
    bib_path: Path,
    screening: list[dict[str, str]],
    search_log: list[dict[str, str]],
    *,
    search_mode: str = "targeted",
) -> tuple[int, list[str]]:
    """Append deduplicated BibTeX seed entries into screening and search_log lists."""
    entries = parse_bibtex_entries(read_text_with_fallback(bib_path))
    existing_dois = {
        fold_doi(cell(r, "doi"))
        for r in screening
        if cell(r, "doi") and not fold_doi(cell(r, "doi")).startswith("10.48550/arxiv.")
    }
    existing_arxiv = {_base_arxiv(cell(r, "arxiv_id")) for r in screening if cell(r, "arxiv_id")}
    existing_openreview = {cell(r, "openreview_id") for r in screening if cell(r, "openreview_id")}
    existing_titles = {_normalize_title_key(cell(r, "title")) for r in screening if cell(r, "title")}

    used_r_nums = [
        int(m.group(1))
        for r in screening
        if (m := re.fullmatch(r"R(\d+)", cell(r, "record_id")))
    ]
    next_r = (max(used_r_nums) + 1) if used_r_nums else 1
    used_s_nums = [
        int(m.group(1))
        for r in screening
        if (m := re.fullmatch(r"S(\d+)", cell(r, "study_id")))
    ]
    next_s = (max(used_s_nums) + 1) if used_s_nums else 1

    today = date.today().isoformat()
    added_ids: list[str] = []
    source_label = f"BibTeX import ({bib_path.name})"
    for entry in entries:
        title = entry.get("title", "").strip()
        doi = _normalize_doi(entry.get("doi", ""))
        url = entry.get("url", "").strip()
        raw_eprint = re.sub(r"^arxiv:", "", entry.get("eprint", "").strip(), flags=re.IGNORECASE)
        explicit_arxiv = raw_eprint if (raw_eprint and ARXIV_ID_RE.match(raw_eprint)) else ""
        arxiv_id, openreview_id = extract_arxiv_and_openreview(doi, url, explicit_arxiv, "")

        if not any((title, doi, arxiv_id, openreview_id)):
            continue
        if doi and not doi.lower().startswith("10.48550/arxiv.") and doi.lower() in existing_dois:
            continue
        if arxiv_id and _base_arxiv(arxiv_id) in existing_arxiv:
            continue
        if openreview_id and openreview_id in existing_openreview:
            continue
        t_key = _normalize_title_key(title)
        if t_key and t_key in existing_titles:
            continue

        rec_id = f"R{next_r:02d}"
        study_id = f"S{next_s:02d}"
        next_r += 1
        next_s += 1

        authors_raw = entry.get("author", "")
        authors_clean = "; ".join(a.strip() for a in re.split(r"\s+and\s+", authors_raw) if a.strip()) if authors_raw else ""
        venue = entry.get("journal") or entry.get("booktitle") or entry.get("howpublished") or ("arXiv" if arxiv_id and not doi else "")
        etype = entry.get("_type", "article")
        if etype in {"inproceedings", "conference"}:
            doc_type = "conference paper"
        elif etype in {"incollection", "book", "inbook"}:
            doc_type = "book chapter"
        elif etype in {"misc", "unpublished"}:
            doc_type = "preprint"
        else:
            doc_type = "journal paper"

        if not url:
            if doi:
                url = f"https://doi.org/{doi}"
            elif openreview_id:
                url = f"https://openreview.net/forum?id={openreview_id}"
            elif arxiv_id:
                url = f"https://arxiv.org/abs/{arxiv_id}"

        new_row = {field: "" for field in CSV_SCHEMAS["screening.csv"]}
        new_row.update(
            {
                "record_id": rec_id,
                "study_id": study_id,
                "title": title,
                "authors": authors_clean,
                "year": entry.get("year", "").strip(),
                "venue": venue,
                "document_type": doc_type,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "openreview_id": openreview_id,
                "source_url": url,
                "candidate_source": source_label,
                "retrieval_date": today,
                "version_relation": "independent",
                "full_text_status": "not_checked",
            }
        )
        screening.append(new_row)
        added_ids.append(rec_id)
        if doi and not doi.lower().startswith("10.48550/arxiv."):
            existing_dois.add(doi.lower())
        if arxiv_id:
            existing_arxiv.add(_base_arxiv(arxiv_id))
        if openreview_id:
            existing_openreview.add(openreview_id)
        if t_key:
            existing_titles.add(t_key)

    if added_ids:
        used_q = [
            int(m.group(1))
            for r in search_log
            if (m := re.fullmatch(r"Q(\d+)", cell(r, "search_id")))
        ]
        next_q = (max(used_q) + 1) if used_q else 1
        years = [int(r["year"]) for r in screening if cell(r, "record_id") in set(added_ids) and cell(r, "year").isdigit()]
        q_row = {field: "" for field in CSV_SCHEMAS["search_log.csv"]}
        q_row.update(
            {
                "search_id": f"Q{next_q:02d}",
                "search_mode": search_mode if search_mode in {"targeted", "systematic"} else "targeted",
                "search_method": "seed_import",
                "source": source_label,
                "query_or_seed": f"Seed BibTeX file: {bib_path.name}",
                "search_date": today,
                "start_year": str(min(years)) if years else "",
                "end_year": str(max(years)) if years else "",
                "hit_count": str(len(entries)),
                "records_exported_or_added": ", ".join(added_ids),
                "stopping_rule_note": "Imported user-supplied BibTeX seed bibliography.",
                "notes": f"Parsed {len(entries)} BibTeX entries; appended {len(added_ids)} unique candidates.",
            }
        )
        search_log.append(q_row)

    return len(added_ids), added_ids


def update_metadata_counts(
    metadata: dict,
    screening: list[dict[str, str]],
    evidence: list[dict[str, str]],
) -> dict:
    updated = dict(metadata)
    updated["candidate_count"] = len(screening)
    updated["keep_count"] = sum(1 for r in screening if cell(r, "final_decision") == "keep")
    updated["exclude_count"] = sum(1 for r in screening if cell(r, "final_decision") == "exclude")
    updated["strong_count"] = sum(1 for r in evidence if cell(r, "evidence_strength") == "strong")
    updated["partial_count"] = sum(1 for r in evidence if cell(r, "evidence_strength") == "partial")

    end_year = updated.get("end_year")
    cutoff_raw = updated.get("cutoff_date")
    if isinstance(end_year, int) and isinstance(cutoff_raw, str) and cutoff_raw:
        try:
            cutoff = date.fromisoformat(cutoff_raw)
            updated["final_year_complete"] = cutoff.year > end_year or (
                cutoff.year == end_year and cutoff.month == 12 and cutoff.day == 31
            )
        except ValueError:
            pass
    return updated


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument(
        "--assign-missing-refs",
        action="store_true",
        help="Assign sequential [N] numbers to evidence_table.csv rows that have an empty ref_no",
    )
    parser.add_argument(
        "--no-draft-refs",
        action="store_true",
        help="Do not render or update the reference list section in review_draft.md",
    )
    parser.add_argument(
        "--no-bib-export",
        action="store_true",
        help="Do not export references.bib and references.csl.json from reference_map.csv",
    )
    parser.add_argument(
        "--import-bib",
        default=None,
        help="Import deduplicated seed records from a BibTeX (.bib) file into screening.csv and search_log.csv",
    )
    parser.add_argument(
        "--bib-style",
        default="auto",
        choices=["auto", "gbt7714-2025", "gbt7714-2015", "apa"],
        help="Rendered draft bibliography format (default: auto -> gbt7714-2025 for Chinese drafts, apa for English)",
    )
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    screening_path = project / "screening.csv"
    evidence_path = project / "evidence_table.csv"
    search_log_path = project / "search_log.csv"
    metadata_path = project / "metadata.json"
    draft_path = project / "review_draft.md"

    screening = read_csv_rows(screening_path)
    evidence = read_csv_rows(evidence_path)
    search_log = read_csv_rows(search_log_path)

    metadata: dict = {}
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    imported_bib_count = 0
    if args.import_bib:
        import_path = Path(args.import_bib).expanduser().resolve()
        if not import_path.is_file():
            raise SystemExit(f"BibTeX seed file does not exist: {import_path}")
        imported_bib_count, _ = import_bibtex_seeds(
            import_path,
            screening,
            search_log,
            search_mode=str(metadata.get("search_mode") or "targeted"),
        )
        if imported_bib_count > 0:
            write_csv_rows(screening_path, CSV_SCHEMAS["screening.csv"], screening, project_dir=project)
            write_csv_rows(search_log_path, CSV_SCHEMAS["search_log.csv"], search_log, project_dir=project)

    if args.assign_missing_refs and assign_missing_ref_nos(evidence):
        write_csv_rows(evidence_path, CSV_SCHEMAS["evidence_table.csv"], evidence, project_dir=project)

    metadata = update_metadata_counts(metadata, screening, evidence)
    if metadata_path.exists():
        atomic_write_json(metadata_path, metadata, project_dir=project, caller="sync_derived.py")
        record_verification_tool(metadata_path, "sync_derived.py")

    reference_map = build_reference_map(screening, evidence)
    write_csv_rows(project / "reference_map.csv", CSV_SCHEMAS["reference_map.csv"], reference_map, project_dir=project)

    bib_path = project / "bibliometrics.csv"
    bib_rows: list[dict[str, str]] = []
    if bib_path.exists():
        existing_bib = read_csv_rows(bib_path)
        bib_rows = sync_bibliometrics_rows(screening, reference_map, existing_bib)
        if bib_rows != existing_bib:
            write_csv_rows(bib_path, CSV_SCHEMAS["bibliometrics.csv"], bib_rows, project_dir=project)

    coverage_audit = build_coverage_audit(screening, evidence, metadata)
    write_csv_rows(project / "coverage_audit.csv", CSV_SCHEMAS["coverage_audit.csv"], coverage_audit, project_dir=project)
    write_project_datapackage(project, caller="sync_derived.py")

    bib_exported = False
    if not args.no_bib_export and reference_map:
        bib_text, csl_items = build_bibtex_and_csl(reference_map, screening, bib_rows)
        atomic_write_text(project / "references.bib", bib_text, encoding="utf-8", project_dir=project, caller="sync_derived.py")
        atomic_write_json(project / "references.csl.json", csl_items, project_dir=project, caller="sync_derived.py")
        bib_exported = True

    resolved_bib_style = args.bib_style
    if not args.no_draft_refs and draft_path.exists() and reference_map:
        draft_text = draft_path.read_text(encoding="utf-8")
        resolved_bib_style = resolve_bib_style(args.bib_style, draft_text)
        synced_draft = sync_draft_references(
            draft_text,
            reference_map,
            screening=screening,
            bibliometrics=bib_rows,
            bib_style=resolved_bib_style,
        )
        if synced_draft != draft_text:
            atomic_write_text(draft_path, synced_draft, encoding="utf-8", project_dir=project, caller="sync_derived.py")

    summary = {
        "project_dir": str(project),
        "synced": {
            "reference_map_rows": len(reference_map),
            "bibliometrics_rows": len(bib_rows),
            "coverage_audit_rows": len(coverage_audit),
            "candidate_count": metadata["candidate_count"],
            "keep_count": metadata["keep_count"],
            "imported_bib_records": imported_bib_count,
            "bib_and_csl_exported": bib_exported,
            "bib_style": resolved_bib_style,
            "datapackage_written": (project / "datapackage.json").is_file(),
            "draft_references_updated": bool(not args.no_draft_refs and draft_path.exists() and reference_map),
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
