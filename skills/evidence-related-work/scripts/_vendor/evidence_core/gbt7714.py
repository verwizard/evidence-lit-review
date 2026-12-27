"""Deterministic GB/T 7714-2025 (default) and GB/T 7714-2015 cross-table bibliography formatter."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .bus_schema import extract_cstr_id, fold_doi
except ImportError:  # pragma: no cover
    from bus_schema import extract_cstr_id, fold_doi  # type: ignore

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
INSTITUTION_ACRONYMS = {
    "WHO", "UNESCO", "IEEE", "ACM", "NASA", "NIST", "ISO", "IEC", "ITU", "W3C", "DARPA", "NIH", "CDC", "FAO", "OECD",
}
ORG_NAME_RE = re.compile(
    r"\b(?:committee|institute|organization|organisation|association|consortium|foundation|group|team|lab|university|collaboration)\b"
    r"|委员会|研究所|学会|协会|实验室|大学|团队|组织",
    re.IGNORECASE,
)


def _cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def split_authors_field(authors_raw: str) -> list[str]:
    text = (authors_raw or "").strip()
    if not text:
        return []
    if ";" in text or "；" in text:
        parts = re.split(r"[;；]+", text)
    elif " and " in text.lower():
        parts = re.split(r"\s+and\s+", text, flags=re.IGNORECASE)
    elif CJK_RE.search(text) and ("、" in text or "," in text or "，" in text):
        parts = re.split(r"[、,，]+", text)
    else:
        parts = [text]
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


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
    authors = split_authors_field(authors_raw)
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
    ref_no = _cell(row, "ref_no")
    authors_fmt = _format_gbt_authors_list(_cell(row, "authors"), profile=profile)
    year = _cell(row, "year") or "n.d."
    title = _cell(row, "title") or "Untitled"
    venue = _cell(row, "venue")
    raw_doi = _cell(row, "doi")
    cstr_id = extract_cstr_id(raw_doi, _cell(row, "source_url"))
    doi = "" if raw_doi.lower().startswith("cstr:") else fold_doi(raw_doi)
    arxiv_id = _cell(row, "arxiv_id")
    openreview_id = _cell(row, "openreview_id")
    url = _cell(row, "source_url")
    retrieval_date = _cell(sc, "retrieval_date")
    strength = _cell(row, "evidence_strength")

    type_tag, is_online = _infer_gbt_type_and_online(
        _cell(sc, "document_type"),
        _cell(bm, "venue_type"),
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
