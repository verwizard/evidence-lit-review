#!/usr/bin/env python3
"""Stdlib-only multi-source academic search, citation snowballing, and bibliometrics enrichment."""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_csv, atomic_write_json, install_loopback_no_proxy, read_csv_rows
    from schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        extract_arxiv_and_openreview,
        extract_cstr_id,
        fold_doi,
        match_ccf_conference_tier,
        record_verification_tool,
    )
except ImportError:  # pragma: no cover
    from .atomic_io import atomic_write_csv, atomic_write_json, install_loopback_no_proxy, read_csv_rows
    from .schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        extract_arxiv_and_openreview,
        extract_cstr_id,
        fold_doi,
        match_ccf_conference_tier,
        record_verification_tool,
    )

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
ARXIV_API_URL = "https://export.arxiv.org/api/query"
S2_BASE_URL = "https://api.semanticscholar.org/graph/v1/paper"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
WITHDRAWN_RE = re.compile(r"\bwithdrawn\b|\bretracted\b", re.IGNORECASE)


def _oa_params(params: dict[str, str], mailto: str | None) -> dict[str, str]:
    out = dict(params)
    if mailto:
        out["mailto"] = mailto
    oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if oa_key:
        out["api_key"] = oa_key
    return out


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def write_csv_rows(
    path: Path,
    fieldnames: list[str],
    rows: list[dict[str, object]],
    *,
    project_dir: Path | None = None,
) -> None:
    atomic_write_csv(path, fieldnames, rows, project_dir=project_dir, caller="lit_search.py")


def normalize_doi(doi: str) -> str:
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE).strip()


def base_arxiv_id(arxiv_id: str) -> str:
    cleaned = re.sub(r"^arxiv:", "", (arxiv_id or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"v\d+$", "", cleaned, flags=re.IGNORECASE).lower()


def normalize_title(title: str) -> str:
    folded = "".join(ch for ch in unicodedata.normalize("NFKD", title or "") if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", " ", folded.lower())).strip()


def build_headers(mailto: str | None = None, s2_api_key: str | None = None) -> dict[str, str]:
    contact = f" (mailto:{mailto})" if mailto else ""
    headers = {
        "User-Agent": f"evidence-lit-review-search/3.3.0{contact}",
        "Accept": "application/json, application/atom+xml;q=0.9, */*;q=0.8",
    }
    if s2_api_key:
        headers["x-api-key"] = s2_api_key
    return headers


def http_get_text(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 15.0,
    max_retries: int = 2,
    backoff_base: float = 0.8,
) -> tuple[int | None, str | None, str | None]:
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return getattr(resp, "status", 200), body, None
        except urllib.error.HTTPError as exc:
            status = exc.code
            if status == 404:
                return 404, None, "not_found"
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            last_err = f"HTTP {status}: {exc.reason}"
            if status == 429 and "insufficient budget" in err_body.lower():
                return 429, None, "HTTP 429: OpenAlex shared IP daily budget exhausted"
            if status in {429, 500, 502, 503, 504} and attempt < max_retries:
                time.sleep(backoff_base * (2**attempt))
                continue
            return status, None, last_err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(backoff_base * (2**attempt))
                continue
            return None, None, last_err
    return None, None, last_err


VENUE_MINOR_WORDS = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}


def normalize_venue_casing(venue: str) -> str:
    """Clean duplicated OpenAlex venue strings ('X - X') and title-case all-lowercase venues."""
    v = re.sub(r"\s+", " ", (venue or "")).strip()
    if not v or v.lower() == "arxiv":
        return v
    # Fold duplicated OpenAlex strings like "IEEE ... CVPR/Proceedings - IEEE ... CVPR/Proceedings"
    if " - " in v:
        left, right = v.split(" - ", 1)
        if left.strip().lower() == right.strip().lower():
            v = left.strip()
    v = re.sub(r"/Proceedings$", "", v, flags=re.IGNORECASE).strip()
    if v != v.lower() or not any(ch.isalpha() for ch in v):
        return v
    words = v.split()
    out: list[str] = []
    for idx, w in enumerate(words):
        if idx > 0 and w in VENUE_MINOR_WORDS:
            out.append(w)
        else:
            out.append(w.capitalize())
    return " ".join(out)


def parse_openalex_work(work: dict) -> dict[str, object] | None:
    if not isinstance(work, dict):
        return None
    title = re.sub(r"\s+", " ", html.unescape((work.get("display_name") or work.get("title") or ""))).strip()
    if not title:
        return None
    year_val = work.get("publication_year")
    year_str = str(year_val) if year_val else ""

    authors: list[str] = []
    for auth in work.get("authorships") or []:
        if isinstance(auth, dict):
            name = ((auth.get("author") or {}).get("display_name") or "").strip()
            if name:
                authors.append(name)

    primary_loc = work.get("primary_location") or {}
    source_obj = primary_loc.get("source") or {}
    venue = normalize_venue_casing((source_obj.get("display_name") or "").strip())
    source_type = (source_obj.get("type") or "").lower()
    work_type = (work.get("type") or "").lower()

    raw_doi = normalize_doi(work.get("doi") or "")
    landing_url = (primary_loc.get("landing_page_url") or "").strip()
    oa_url = ((work.get("open_access") or {}).get("oa_url") or "").strip()

    arxiv_id = ""
    openreview_id = ""
    for loc in [primary_loc, *(work.get("locations") or [])]:
        if not isinstance(loc, dict):
            continue
        for candidate_url in (loc.get("landing_page_url") or "", loc.get("pdf_url") or ""):
            ax, or_id = extract_arxiv_and_openreview(raw_doi, candidate_url, arxiv_id, openreview_id)
            arxiv_id = arxiv_id or ax
            openreview_id = openreview_id or or_id

    ax2, or2 = extract_arxiv_and_openreview(raw_doi, landing_url or oa_url, arxiv_id, openreview_id)
    arxiv_id = arxiv_id or ax2
    openreview_id = openreview_id or or2

    if "conference" in source_type or work_type == "proceedings-article" or openreview_id:
        doc_type = "conference paper"
        venue_type = "conference"
    elif work_type in {"preprint", "posted-content"} or (venue.lower() == "arxiv") or (raw_doi.lower().startswith("10.48550/arxiv.") and not venue):
        doc_type = "preprint"
        venue_type = "preprint"
        venue = venue or "arXiv"
    elif "book" in work_type:
        doc_type = "book chapter"
        venue_type = "book_chapter"
    else:
        doc_type = "journal paper"
        venue_type = "journal"

    # Keep non-arXiv publisher DOIs clean on formal conference/journal records
    clean_doi = "" if (doc_type != "preprint" and raw_doi.lower().startswith("10.48550/arxiv.")) else raw_doi
    source_url = (f"https://doi.org/{clean_doi}" if clean_doi else "") or landing_url or oa_url or (work.get("id") or "")

    return {
        "title": title,
        "authors": "; ".join(authors),
        "year": year_str,
        "venue": venue,
        "document_type": doc_type,
        "venue_type": venue_type,
        "doi": clean_doi,
        "arxiv_id": arxiv_id,
        "openreview_id": openreview_id,
        "source_url": source_url,
        "openalex_id": (work.get("id") or "").rsplit("/", 1)[-1],
        "cited_by_count": work.get("cited_by_count"),
        "is_retracted": bool(work.get("is_retracted")),
        "referenced_works": work.get("referenced_works") or [],
        "origin_source": "OpenAlex",
    }


def search_openalex(
    query: str,
    *,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    sort_by: str,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[list[dict[str, object]], int | None, str | None]:
    filters: list[str] = []
    if start_year:
        filters.append(f"from_publication_date:{start_year}-01-01")
    if end_year:
        filters.append(f"to_publication_date:{end_year}-12-31")
    fetch_limit = min(100, max(25, max_results * 3)) if sort_by == "citations" else max(1, min(50, max_results))
    params: dict[str, str] = {
        "search": query,
        "per-page": str(fetch_limit),
    }
    if filters:
        params["filter"] = ",".join(filters)
    params = _oa_params(params, mailto)

    url = f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], None, err or f"HTTP {status}"
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return [], None, f"json_error: {exc}"
    total_hits = (payload.get("meta") or {}).get("count")
    items = [p for w in (payload.get("results") or []) if (p := parse_openalex_work(w))]
    if sort_by == "citations":
        items.sort(key=lambda it: int(it.get("cited_by_count") or 0), reverse=True)
    return items[:max_results], total_hits, None


def parse_crossref_work(msg: dict) -> dict[str, object] | None:
    if not isinstance(msg, dict):
        return None
    titles = msg.get("title") or []
    title = re.sub(r"\s+", " ", html.unescape(str(titles[0] if titles else ""))).strip()
    if not title:
        return None
    date_parts = (
        (msg.get("published") or {}).get("date-parts")
        or (msg.get("published-print") or {}).get("date-parts")
        or (msg.get("published-online") or {}).get("date-parts")
        or (msg.get("issued") or {}).get("date-parts")
        or [[None]]
    )
    year_val = date_parts[0][0] if (date_parts and date_parts[0] and date_parts[0][0]) else None
    year_str = str(year_val) if year_val else ""

    authors: list[str] = []
    for auth in msg.get("author") or []:
        if isinstance(auth, dict):
            giv = (auth.get("given") or "").strip()
            fam = (auth.get("family") or "").strip()
            full = f"{giv} {fam}".strip() or (auth.get("name") or "").strip()
            if full:
                authors.append(full)

    containers = msg.get("container-title") or []
    venue = re.sub(r"\s+", " ", html.unescape(str(containers[0] if containers else ""))).strip()
    work_type = str(msg.get("type") or "").lower()
    raw_doi = normalize_doi(msg.get("DOI") or "")
    raw_url = str(msg.get("URL") or "").strip()
    arxiv_id, openreview_id = extract_arxiv_and_openreview(raw_doi, raw_url)

    if work_type == "proceedings-article" or openreview_id_or_conf(venue, openreview_id):
        doc_type, vtype = "conference paper", "conference"
    elif work_type in {"posted-content", "preprint"} or raw_doi.lower().startswith("10.48550/arxiv."):
        doc_type, vtype = "preprint", "preprint"
        venue = venue or "arXiv"
    elif "book" in work_type:
        doc_type, vtype = "book chapter", "book_chapter"
    else:
        doc_type, vtype = "journal paper", "journal"

    is_retracted = False
    for upd in msg.get("update-to") or []:
        if isinstance(upd, dict) and "retract" in str(upd.get("type") or "").lower():
            is_retracted = True
    if WITHDRAWN_RE.search(title):
        is_retracted = True

    clean_doi = "" if (doc_type != "preprint" and raw_doi.lower().startswith("10.48550/arxiv.")) else raw_doi
    source_url = (f"https://doi.org/{clean_doi}" if clean_doi else "") or raw_url
    return {
        "title": title,
        "authors": "; ".join(authors),
        "year": year_str,
        "venue": venue,
        "document_type": doc_type,
        "venue_type": vtype,
        "doi": clean_doi,
        "arxiv_id": arxiv_id,
        "openreview_id": openreview_id,
        "source_url": source_url,
        "openalex_id": "",
        "cited_by_count": msg.get("is-referenced-by-count"),
        "is_retracted": is_retracted,
        "crossref_references": msg.get("reference") or [],
        "origin_source": "Crossref",
    }


def search_crossref(
    query: str,
    *,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    sort_by: str,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[list[dict[str, object]], int | None, str | None]:
    filters: list[str] = []
    if start_year:
        filters.append(f"from-pub-date:{start_year}-01-01")
    if end_year:
        filters.append(f"until-pub-date:{end_year}-12-31")
    fetch_rows = (
        max(1, min(50, max(15, max_results * 3)))
        if sort_by == "citations"
        else max(1, min(50, max_results))
    )
    params: dict[str, str] = {
        "query": query,
        "rows": str(fetch_rows),
    }
    if filters:
        params["filter"] = ",".join(filters)
    if mailto:
        params["mailto"] = mailto

    url = f"{CROSSREF_WORKS_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], None, err or f"HTTP {status}"
    try:
        msg = (json.loads(body).get("message") or {})
    except json.JSONDecodeError as exc:
        return [], None, f"json_error: {exc}"
    total_hits = msg.get("total-results")
    items = [p for w in (msg.get("items") or []) if (p := parse_crossref_work(w))]
    if sort_by == "citations":
        items.sort(key=lambda x: int(x.get("cited_by_count") or 0), reverse=True)
    return items[:max_results], total_hits, None


def lookup_crossref_batch_dois(
    dois: list[str],
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> dict[str, dict[str, object]]:
    by_doi: dict[str, dict[str, object]] = {}
    clean_dois = [normalize_doi(d) for d in dois if normalize_doi(d)]
    if not clean_dois:
        return by_doi
    for idx in range(0, len(clean_dois), 25):
        chunk = clean_dois[idx : idx + 25]
        params: dict[str, str] = {
            "filter": ",".join(f"doi:{d}" for d in chunk),
            "rows": str(len(chunk)),
        }
        if mailto:
            params["mailto"] = mailto
        st, body, _ = http_get_text(f"{CROSSREF_WORKS_URL}?{urllib.parse.urlencode(params)}", headers=headers, timeout=timeout)
        if st == 200 and body:
            try:
                items = (json.loads(body).get("message") or {}).get("items") or []
            except json.JSONDecodeError:
                items = []
            for raw in items:
                if parsed := parse_crossref_work(raw):
                    dk = normalize_doi(str(parsed.get("doi") or "")).lower()
                    if dk:
                        by_doi[dk] = parsed
    return by_doi


def snowball_crossref_backward(
    seed_doi: str,
    *,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[str, list[dict[str, object]], int, str | None]:
    """Fallback backward reference snowballing via Crossref /works/{doi} when OpenAlex is rate-limited."""
    clean = normalize_doi(seed_doi)
    if not clean:
        return "", [], 0, "no_seed_doi"
    params = {"mailto": mailto} if mailto else {}
    q_suffix = f"?{urllib.parse.urlencode(params)}" if params else ""
    url = f"{CROSSREF_WORKS_URL}/{urllib.parse.quote(clean, safe='')}{q_suffix}"
    st, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if st != 200 or not body:
        return "", [], 0, err or f"HTTP {st}"
    try:
        msg = json.loads(body).get("message") or {}
    except json.JSONDecodeError as exc:
        return "", [], 0, f"json_error: {exc}"
    parsed_seed = parse_crossref_work(msg)
    seed_title = str(parsed_seed["title"]) if parsed_seed else clean
    refs = msg.get("reference") or []
    ref_dois = [normalize_doi(r.get("DOI") or "") for r in refs if isinstance(r, dict) and r.get("DOI")]
    resolved_map = lookup_crossref_batch_dois(ref_dois[:50], headers=headers, mailto=mailto, timeout=timeout)
    items: list[dict[str, object]] = []
    for item in resolved_map.values():
        yr_str = str(item.get("year") or "")
        if yr_str.isdigit():
            yr = int(yr_str)
            if (start_year and yr < start_year) or (end_year and yr > end_year):
                continue
        items.append(item)
    items.sort(key=lambda x: int(x.get("cited_by_count") or 0), reverse=True)
    return seed_title, items[:max_results], len(refs), None


ARXIV_TOKEN_RE = re.compile(
    r'(?:(?:all|ti|abs|au|cat|co|jr|rn|id):)?"[^"]+"|[()]|[^\s()"]+',
    re.IGNORECASE,
)
ARXIV_PREFIX_RE = re.compile(r"^(?:all|ti|abs|au|cat|co|jr|rn|id):", re.IGNORECASE)
ARXIV_BOOL_OPS = {"AND", "OR", "ANDNOT"}
ARXIV_STOPWORDS = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}


def build_arxiv_search_query(query: str) -> str:
    """Translate a user query into valid arXiv search_query syntax preserving quotes, parens, and booleans."""
    raw = (query or "").strip()
    if not raw:
        return ""
    tokens = ARXIV_TOKEN_RE.findall(raw)
    if not tokens:
        return f"all:{raw}"
    has_non_stopword = any(
        tok not in {"(", ")"}
        and tok not in ARXIV_BOOL_OPS
        and (
            tok.startswith('"')
            or bool(ARXIV_PREFIX_RE.match(tok))
            or tok.strip(":;,!?") not in ARXIV_STOPWORDS
        )
        for tok in tokens
    )
    out: list[str] = []
    prev_kind = ""  # "operand", "op", "lparen", "rparen"
    for tok in tokens:
        if tok == "(":
            if prev_kind in {"operand", "rparen"}:
                out.append("AND")
            out.append("(")
            prev_kind = "lparen"
        elif tok == ")":
            out.append(")")
            prev_kind = "rparen"
        elif tok in ARXIV_BOOL_OPS and prev_kind in {"operand", "rparen"}:
            out.append(tok)
            prev_kind = "op"
        else:
            if ARXIV_PREFIX_RE.match(tok) or tok.startswith('"'):
                formatted = tok if ARXIV_PREFIX_RE.match(tok) else f"all:{tok}"
            else:
                cleaned = tok.strip(":;,!?")
                if not cleaned:
                    continue
                if has_non_stopword and cleaned in ARXIV_STOPWORDS:
                    continue
                formatted = f"all:{cleaned}"
            if prev_kind in {"operand", "rparen"}:
                out.append("AND")
            out.append(formatted)
            prev_kind = "operand"
    # Strip trailing dangling operator if malformed input ended with AND/OR
    while out and out[-1] in ARXIV_BOOL_OPS:
        out.pop()
    joined = " ".join(out)
    joined = re.sub(r"\(\s+", "(", joined)
    joined = re.sub(r"\s+\)", ")", joined)
    return joined


def search_arxiv(
    query: str,
    *,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    headers: dict[str, str],
    timeout: float,
) -> tuple[list[dict[str, object]], int | None, str | None]:
    arxiv_q = build_arxiv_search_query(query) or f"all:{query}"
    params = {
        "search_query": arxiv_q,
        "start": "0",
        "max_results": str(max(1, min(50, max_results * 2))),
        "sortBy": "relevance",
    }
    url = f"{ARXIV_API_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], None, err or f"HTTP {status}"
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        return [], None, f"xml_error: {exc}"

    total_el = root.find("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
    total_hits = int(total_el.text) if (total_el is not None and (total_el.text or "").isdigit()) else None

    items: list[dict[str, object]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        title_el = entry.find("atom:title", ATOM_NS)
        title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
        if not title or title.lower() == "error":
            continue
        pub_el = entry.find("atom:published", ATOM_NS)
        year_str = (pub_el.text or "")[:4] if pub_el is not None else ""
        if year_str.isdigit():
            yr = int(year_str)
            if (start_year and yr < start_year) or (end_year and yr > end_year):
                continue

        id_el = entry.find("atom:id", ATOM_NS)
        id_url = (id_el.text or "").strip() if id_el is not None else ""
        arxiv_id, _ = extract_arxiv_and_openreview("", id_url)
        arxiv_id = re.sub(r"v\d+$", "", arxiv_id)

        authors = [
            (name_el.text or "").strip()
            for auth in entry.findall("atom:author", ATOM_NS)
            if (name_el := auth.find("atom:name", ATOM_NS)) is not None and (name_el.text or "").strip()
        ]
        doi_el = entry.find("arxiv:doi", ATOM_NS)
        jref_el = entry.find("arxiv:journal_ref", ATOM_NS)
        pub_doi = normalize_doi(doi_el.text or "") if doi_el is not None else ""
        jref = re.sub(r"\s+", " ", (jref_el.text or "")).strip() if jref_el is not None else ""

        summary_el = entry.find("atom:summary", ATOM_NS)
        comment_el = entry.find("arxiv:comment", ATOM_NS)
        notes_blob = " ".join(el.text or "" for el in (summary_el, comment_el) if el is not None)
        is_retracted = bool(WITHDRAWN_RE.search(notes_blob))

        doc_type = "journal paper" if (pub_doi or jref) else "preprint"
        venue = jref or "arXiv"
        doi_val = pub_doi or (f"10.48550/arXiv.{arxiv_id}" if arxiv_id else "")
        src_url = f"https://doi.org/{pub_doi}" if pub_doi else (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else id_url)

        items.append(
            {
                "title": title,
                "authors": "; ".join(authors),
                "year": year_str,
                "venue": venue,
                "document_type": doc_type,
                "venue_type": "journal" if doc_type == "journal paper" else "preprint",
                "doi": doi_val,
                "arxiv_id": arxiv_id,
                "openreview_id": "",
                "source_url": src_url,
                "openalex_id": "",
                "cited_by_count": None,
                "is_retracted": is_retracted,
                "origin_source": "arXiv",
            }
        )
        if len(items) >= max_results:
            break
    return items, total_hits, None


def search_semantic_scholar(
    query: str,
    *,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    headers: dict[str, str],
    timeout: float,
) -> tuple[list[dict[str, object]], int | None, str | None]:
    params: dict[str, str] = {
        "query": query,
        "limit": str(max(1, min(50, max_results))),
        "fields": "title,authors,year,venue,publicationTypes,externalIds,url,citationCount,openAccessPdf",
    }
    if start_year and end_year:
        params["year"] = f"{start_year}-{end_year}"
    elif start_year:
        params["year"] = f"{start_year}-"
    elif end_year:
        params["year"] = f"-{end_year}"

    url = f"{S2_BASE_URL}/search?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], None, err or f"HTTP {status}"
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return [], None, f"json_error: {exc}"

    total_hits = payload.get("total")
    items: list[dict[str, object]] = []
    for p in payload.get("data") or []:
        parsed = _parse_s2_paper(p)
        if parsed:
            items.append(parsed)
    return items[:max_results], total_hits, None


def _parse_s2_paper(paper: dict) -> dict[str, object] | None:
    if not isinstance(paper, dict):
        return None
    title = (paper.get("title") or "").strip()
    if not title:
        return None
    authors = [a.get("name", "").strip() for a in (paper.get("authors") or []) if isinstance(a, dict) and a.get("name")]
    year_val = paper.get("year")
    year_str = str(year_val) if year_val else ""
    venue = (paper.get("venue") or "").strip()
    ext = paper.get("externalIds") or {}
    doi = normalize_doi(ext.get("DOI") or "")
    arxiv_id = (ext.get("ArXiv") or "").strip()
    oa_pdf = ((paper.get("openAccessPdf") or {}).get("url") or "").strip()
    s2_url = (paper.get("url") or "").strip()
    ax2, or_id = extract_arxiv_and_openreview(doi, oa_pdf or s2_url, arxiv_id, "")
    arxiv_id = arxiv_id or ax2

    pub_types = {str(t).lower() for t in (paper.get("publicationTypes") or [])}
    if "conference" in pub_types or openreview_id_or_conf(venue, or_id):
        doc_type, vtype = "conference paper", "conference"
    elif venue.lower() == "arxiv" or (arxiv_id and not venue and not doi):
        doc_type, vtype = "preprint", "preprint"
        venue = venue or "arXiv"
    else:
        doc_type, vtype = "journal paper", "journal"

    clean_doi = "" if (doc_type != "preprint" and doi.lower().startswith("10.48550/arxiv.")) else doi
    src_url = (f"https://doi.org/{clean_doi}" if clean_doi else "") or oa_pdf or s2_url
    return {
        "title": title,
        "authors": "; ".join(authors),
        "year": year_str,
        "venue": venue,
        "document_type": doc_type,
        "venue_type": vtype,
        "doi": clean_doi,
        "arxiv_id": arxiv_id,
        "openreview_id": or_id,
        "source_url": src_url,
        "openalex_id": "",
        "cited_by_count": paper.get("citationCount"),
        "is_retracted": False,
        "origin_source": "SemanticScholar",
    }


def openreview_id_or_conf(venue: str, openreview_id: str) -> bool:
    if openreview_id:
        return True
    v = (venue or "").lower()
    return any(tok in v for tok in ("conference", "proceedings", "icml", "neurips", "iclr", "cvpr", "iccv", "eccv", "aaai", "acl", "emnlp"))


def resolve_seed_to_openalex_work(
    seed: str,
    screening: list[dict[str, str]],
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[dict | None, str | None]:
    token = seed.strip()
    sc_by_id = {cell(r, "record_id"): r for r in screening if cell(r, "record_id")}
    title_fallback = ""
    if token in sc_by_id:
        row = sc_by_id[token]
        title_fallback = cell(row, "title")
        if cell(row, "doi"):
            token = cell(row, "doi")
        elif cell(row, "arxiv_id"):
            token = f"10.48550/arXiv.{cell(row, 'arxiv_id')}"
        else:
            token = title_fallback

    params = _oa_params({}, mailto)
    q_suffix = f"?{urllib.parse.urlencode(params)}" if params else ""

    is_explicit_id = False
    if re.fullmatch(r"W\d+", token, flags=re.IGNORECASE):
        is_explicit_id = True
        url = f"{OPENALEX_WORKS_URL}/{token.upper()}{q_suffix}"
        st, body, err = http_get_text(url, headers=headers, timeout=timeout)
        if st == 200 and body:
            return json.loads(body), None
        if st == 429:
            return None, err

    if token.lower().startswith("arxiv:") or ARXIV_ID_RE.fullmatch(token):
        is_explicit_id = True
        token = f"10.48550/arXiv.{base_arxiv_id(token)}"
    elif "arxiv.org/" in token.lower():
        ax_extracted, _ = extract_arxiv_and_openreview("", token)
        if ax_extracted:
            is_explicit_id = True
            token = f"10.48550/arXiv.{base_arxiv_id(ax_extracted)}"

    if token.startswith("10.") or "doi.org/" in token.lower():
        is_explicit_id = True
        clean = normalize_doi(token)
        doi_url = f"{OPENALEX_WORKS_URL}/https://doi.org/{urllib.parse.quote(clean, safe='')}{q_suffix}"
        st, body, err = http_get_text(doi_url, headers=headers, timeout=timeout)
        if st == 200 and body:
            return json.loads(body), None
        if st == 429:
            return None, err

    lookup_title = title_fallback or ("" if is_explicit_id else token)
    if lookup_title:
        s_params = _oa_params({"search": lookup_title, "per-page": "5"}, mailto)
        st, body, err = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(s_params)}", headers=headers, timeout=timeout)
        if st == 200 and body:
            results = json.loads(body).get("results") or []
            norm_q = normalize_title(lookup_title)
            best_work: dict | None = None
            best_sim = 0.0
            for cand in results:
                cand_title = html.unescape(str(cand.get("display_name") or cand.get("title") or ""))
                sim = SequenceMatcher(None, norm_q, normalize_title(cand_title)).ratio()
                if sim > best_sim:
                    best_sim = sim
                    best_work = cand
            if best_work is not None and best_sim >= 0.85:
                return best_work, None
        return None, err or "seed_not_found"
    return None, "seed_not_found"


def snowball_openalex(
    seed_work: dict,
    *,
    direction: str,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> dict[str, tuple[list[dict[str, object]], int, str | None]]:
    """Return {'backward': (works, total_refs, err), 'forward': (works, total_cites, err)}."""
    out: dict[str, tuple[list[dict[str, object]], int, str | None]] = {}
    work_id = (seed_work.get("id") or "").rsplit("/", 1)[-1]

    if direction in {"both", "backward"}:
        ref_ids = [
            r.rsplit("/", 1)[-1]
            for r in (seed_work.get("referenced_works") or [])
            if isinstance(r, str) and r.rsplit("/", 1)[-1].startswith("W")
        ]
        total_refs = len(ref_ids)
        b_items: list[dict[str, object]] = []
        b_err: str | None = None
        if ref_ids:
            batch = ref_ids[:50]
            filters = [f"openalex:{'|'.join(batch)}"]
            if start_year:
                filters.append(f"from_publication_date:{start_year}-01-01")
            if end_year:
                filters.append(f"to_publication_date:{end_year}-12-31")
            params = _oa_params(
                {
                    "filter": ",".join(filters),
                    "per-page": str(min(50, max(1, max_results))),
                    "sort": "cited_by_count:desc",
                },
                mailto,
            )
            st, body, err = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}", headers=headers, timeout=timeout)
            if st == 200 and body:
                for w in json.loads(body).get("results") or []:
                    if parsed := parse_openalex_work(w):
                        b_items.append(parsed)
            else:
                b_err = err or f"HTTP {st}"
        out["backward"] = (b_items[:max_results], total_refs, b_err)

    if direction in {"both", "forward"} and work_id:
        filters = [f"cites:{work_id}"]
        if start_year:
            filters.append(f"from_publication_date:{start_year}-01-01")
        if end_year:
            filters.append(f"to_publication_date:{end_year}-12-31")
        params = _oa_params(
            {
                "filter": ",".join(filters),
                "per-page": str(min(50, max(1, max_results))),
                "sort": "cited_by_count:desc",
            },
            mailto,
        )
        st, body, err = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}", headers=headers, timeout=timeout)
        f_items: list[dict[str, object]] = []
        f_err: str | None = None
        total_cites = int(seed_work.get("cited_by_count") or 0)
        if st == 200 and body:
            payload = json.loads(body)
            total_cites = int((payload.get("meta") or {}).get("count") or total_cites)
            for w in payload.get("results") or []:
                if parsed := parse_openalex_work(w):
                    f_items.append(parsed)
        else:
            f_err = err or f"HTTP {st}"
        out["forward"] = (f_items[:max_results], total_cites, f_err)

    return out


class CandidateDeduplicator:
    """Four-tier deduplicator across DOI, base arXiv ID, OpenReview ID, and high title similarity."""

    def __init__(self, existing_rows: list[dict[str, str]]) -> None:
        self.dois: set[str] = set()
        self.arxiv_ids: set[str] = set()
        self.openreview_ids: set[str] = set()
        self.norm_titles: list[str] = []
        self.doi_to_idx: dict[str, int] = {}
        self.arxiv_to_idx: dict[str, int] = {}
        self.or_to_idx: dict[str, int] = {}
        self.title_entries: list[tuple[str, int]] = []
        for idx, row in enumerate(existing_rows):
            self.register(row, row_idx=idx)

    def find_duplicate_index(self, item: dict[str, object]) -> int | None:
        d = normalize_doi(str(item.get("doi") or "")).lower()
        if d and not d.startswith("10.48550/arxiv.") and d in self.doi_to_idx:
            return self.doi_to_idx[d]
        ax = base_arxiv_id(str(item.get("arxiv_id") or ""))
        if ax and ax in self.arxiv_to_idx:
            return self.arxiv_to_idx[ax]
        or_id = str(item.get("openreview_id") or "").strip()
        if or_id and or_id in self.or_to_idx:
            return self.or_to_idx[or_id]
        nt = normalize_title(str(item.get("title") or ""))
        if nt:
            for existing_nt, idx in self.title_entries:
                if nt == existing_nt or (
                    abs(len(nt) - len(existing_nt)) <= 20
                    and SequenceMatcher(None, nt, existing_nt).ratio() >= 0.92
                ):
                    return idx
        return None

    def is_duplicate(self, item: dict[str, object]) -> bool:
        return self.find_duplicate_index(item) is not None

    def register(self, item: dict[str, object], row_idx: int | None = None) -> None:
        idx = row_idx if row_idx is not None else len(self.title_entries)
        d = normalize_doi(str(item.get("doi") or "")).lower()
        if d and not d.startswith("10.48550/arxiv."):
            self.dois.add(d)
            self.doi_to_idx.setdefault(d, idx)
        ax = base_arxiv_id(str(item.get("arxiv_id") or ""))
        if ax:
            self.arxiv_ids.add(ax)
            self.arxiv_to_idx.setdefault(ax, idx)
        or_id = str(item.get("openreview_id") or "").strip()
        if or_id:
            self.openreview_ids.add(or_id)
            self.or_to_idx.setdefault(or_id, idx)
        nt = normalize_title(str(item.get("title") or ""))
        if nt:
            if nt not in self.norm_titles:
                self.norm_titles.append(nt)
                self.title_entries.append((nt, idx))


def _can_upgrade_preprint_row(existing_row: dict[str, str], item: dict[str, object]) -> bool:
    """Return True when an unfinalized preprint row can be upgraded in-place by a peer-reviewed record."""
    if cell(existing_row, "final_decision"):
        return False
    existing_dt = cell(existing_row, "document_type").lower()
    existing_venue = cell(existing_row, "venue").lower()
    existing_doi = normalize_doi(cell(existing_row, "doi")).lower()
    is_existing_preprint = existing_dt == "preprint" or (
        existing_venue == "arxiv" and (not existing_doi or existing_doi.startswith("10.48550/arxiv."))
    )
    if not is_existing_preprint:
        return False
    new_dt = str(item.get("document_type") or "").strip().lower()
    new_venue = str(item.get("venue") or "").strip()
    new_doi = normalize_doi(str(item.get("doi") or "")).lower()
    has_peer_venue = bool(new_venue) and new_venue.lower() != "arxiv"
    has_pub_doi = bool(new_doi) and not new_doi.startswith("10.48550/arxiv.")
    return new_dt in {"conference paper", "journal paper", "book chapter"} and (has_pub_doi or has_peer_venue)


def append_candidates(
    items: list[dict[str, object]],
    screening: list[dict[str, str]],
    deduper: CandidateDeduplicator,
    *,
    search_id: str,
    source_label: str,
) -> list[str]:
    used_r = [int(m.group(1)) for r in screening if (m := re.fullmatch(r"R(\d+)", cell(r, "record_id")))]
    next_r = (max(used_r) + 1) if used_r else 1
    used_s = [int(m.group(1)) for r in screening if (m := re.fullmatch(r"S(\d+)", cell(r, "study_id")))]
    next_s = (max(used_s) + 1) if used_s else 1
    today = date.today().isoformat()
    added_ids: list[str] = []

    for item in items:
        dup_idx = deduper.find_duplicate_index(item)
        if dup_idx is not None:
            if 0 <= dup_idx < len(screening) and _can_upgrade_preprint_row(screening[dup_idx], item):
                existing = screening[dup_idx]
                new_doi = str(item.get("doi") or "").strip()
                new_venue = str(item.get("venue") or "").strip()
                new_year = str(item.get("year") or "").strip()
                new_dt = str(item.get("document_type") or "").strip()
                new_url = str(item.get("source_url") or "").strip()
                new_or = str(item.get("openreview_id") or "").strip()
                new_ax = str(item.get("arxiv_id") or "").strip()
                if not cell(existing, "arxiv_id") and new_ax:
                    existing["arxiv_id"] = new_ax
                if new_venue:
                    existing["venue"] = new_venue
                if new_dt:
                    existing["document_type"] = new_dt
                if new_year:
                    existing["year"] = new_year
                if new_doi and not normalize_doi(new_doi).lower().startswith("10.48550/arxiv."):
                    existing["doi"] = new_doi
                elif normalize_doi(cell(existing, "doi")).lower().startswith("10.48550/arxiv."):
                    existing["doi"] = ""
                if new_or and not cell(existing, "openreview_id"):
                    existing["openreview_id"] = new_or
                if new_url:
                    existing["source_url"] = new_url
                if not cell(existing, "authors") and str(item.get("authors") or "").strip():
                    existing["authors"] = str(item.get("authors") or "").strip()
                upg_note = f"upgraded via {search_id} {source_label}"
                if upg_note not in cell(existing, "candidate_source"):
                    existing["candidate_source"] = f"{cell(existing, 'candidate_source')}; {upg_note}".strip("; ")
                deduper.register(existing, row_idx=dup_idx)
            continue

        row_idx = len(screening)
        deduper.register(item, row_idx=row_idx)
        rec_id = f"R{next_r:02d}"
        study_id = f"S{next_s:02d}"
        next_r += 1
        next_s += 1

        is_ret = bool(item.get("is_retracted"))
        row = {f: "" for f in CSV_SCHEMAS["screening.csv"]}
        row.update(
            {
                "record_id": rec_id,
                "study_id": study_id,
                "title": str(item.get("title") or ""),
                "authors": str(item.get("authors") or ""),
                "year": str(item.get("year") or ""),
                "venue": str(item.get("venue") or ""),
                "document_type": str(item.get("document_type") or "journal paper"),
                "doi": str(item.get("doi") or ""),
                "arxiv_id": str(item.get("arxiv_id") or ""),
                "openreview_id": str(item.get("openreview_id") or ""),
                "source_url": str(item.get("source_url") or ""),
                "candidate_source": f"{search_id} {source_label}",
                "retrieval_date": today,
                "version_relation": "independent",
                "full_text_status": "not_checked",
            }
        )
        if is_ret:
            row["pass_a_decision"] = "keep"
            row["pass_a_reason"] = "Topically matched search query."
            row["pass_b_decision"] = "exclude"
            row["screening_reason"] = "Auto-excluded: record flagged as retracted or withdrawn by bibliographic index."
            row["final_decision"] = "exclude"
        screening.append(row)
        added_ids.append(rec_id)
    return added_ids


def next_search_id(search_log: list[dict[str, str]]) -> str:
    used = [int(m.group(1)) for r in search_log if (m := re.fullmatch(r"Q(\d+)", cell(r, "search_id")))]
    nxt = (max(used) + 1) if used else 1
    return f"Q{nxt:02d}"


def infer_venue_type_from_doc_type(doc_type: str, venue: str) -> str:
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


def enrich_project_bibliometrics(
    project: Path,
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> dict[str, int]:
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    bib_path = project / "bibliometrics.csv"
    existing_bib = {cell(r, "record_id"): r for r in read_csv_rows(bib_path) if cell(r, "record_id")}
    ev_by_id = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}

    kept_rows = [r for r in screening if cell(r, "final_decision") == "keep"]
    # Batch lookup DOIs in OpenAlex first
    dois = sorted(
        {
            normalize_doi(cell(r, "doi"))
            for r in kept_rows
            if cell(r, "doi") and not cell(r, "doi").lower().startswith("10.48550/arxiv.")
        }
    )
    oa_by_doi: dict[str, dict[str, object]] = {}
    oa_rate_limited = False
    if dois:
        for i in range(0, len(dois), 50):
            chunk = dois[i : i + 50]
            params = _oa_params(
                {
                    "filter": "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk),
                    "per-page": str(len(chunk)),
                },
                mailto,
            )
            st, body, _ = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}", headers=headers, timeout=timeout)
            if st == 429:
                oa_rate_limited = True
                break
            if st == 200 and body:
                for w in json.loads(body).get("results") or []:
                    if parsed := parse_openalex_work(w):
                        d_key = normalize_doi(str(parsed.get("doi") or "")).lower()
                        if d_key:
                            oa_by_doi[d_key] = parsed

    missing_dois = [d for d in dois if d.lower() not in oa_by_doi]
    cr_by_doi: dict[str, dict[str, object]] = {}
    if missing_dois:
        cr_by_doi = lookup_crossref_batch_dois(missing_dois, headers=headers, mailto=mailto, timeout=timeout)

    today = date.today().isoformat()
    updated_rows: list[dict[str, object]] = []
    citations_filled = 0
    ccf_filled = 0

    for sc in kept_rows:
        rid = cell(sc, "record_id")
        ev = ev_by_id.get(rid, {})
        prev = existing_bib.get(rid, {})
        row = {f: cell(prev, f) for f in CSV_SCHEMAS["bibliometrics.csv"]}
        row["record_id"] = rid
        row["ref_no"] = cell(ev, "ref_no") or cell(prev, "ref_no")
        venue = cell(sc, "venue") or cell(prev, "venue")
        row["venue"] = venue
        vtype = cell(prev, "venue_type") or infer_venue_type_from_doc_type(cell(sc, "document_type"), venue)
        row["venue_type"] = vtype

        # Deterministic CCF conference tier lookup
        if not row["conference_tier"]:
            tier, tier_src = match_ccf_conference_tier(venue, vtype)
            if tier:
                row["conference_tier"] = tier
                row["conference_tier_source"] = tier_src
                ccf_filled += 1

        # Live OpenAlex citation count lookup (with Crossref DOI fallback when OpenAlex is rate-limited)
        doi_norm = normalize_doi(cell(sc, "doi")).lower()
        matched_work = oa_by_doi.get(doi_norm) if doi_norm else None
        cit_source = "OpenAlex"
        if matched_work is None and doi_norm and doi_norm in cr_by_doi:
            matched_work = cr_by_doi[doi_norm]
            cit_source = "Crossref"
        if matched_work is None and not oa_rate_limited and cell(sc, "title"):
            t_params = _oa_params({"search": cell(sc, "title"), "per-page": "3"}, mailto)
            st, body, _ = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(t_params)}", headers=headers, timeout=timeout)
            if st == 429:
                oa_rate_limited = True
            elif st == 200 and body:
                for w in json.loads(body).get("results") or []:
                    cand = parse_openalex_work(w)
                    if cand and SequenceMatcher(None, normalize_title(cell(sc, "title")), normalize_title(str(cand["title"]))).ratio() >= 0.88:
                        matched_work = cand
                        cit_source = "OpenAlex"
                        break
        if matched_work is None and cell(sc, "title") and oa_rate_limited:
            cr_items, _, _ = search_crossref(
                cell(sc, "title"),
                start_year=None,
                end_year=None,
                max_results=3,
                sort_by="relevance",
                headers=headers,
                mailto=mailto,
                timeout=timeout,
            )
            for cand in cr_items:
                if SequenceMatcher(None, normalize_title(cell(sc, "title")), normalize_title(str(cand["title"]))).ratio() >= 0.88:
                    matched_work = cand
                    cit_source = "Crossref"
                    break

        if matched_work and matched_work.get("cited_by_count") is not None:
            row["citation_count"] = str(int(matched_work["cited_by_count"]))
            row["citation_source"] = cit_source
            row["citation_as_of"] = today
            citations_filled += 1

        has_jif = bool(row["journal_impact_factor"])
        has_cas = bool(row["cas_quartile"])
        has_ctier = bool(row["conference_tier"])
        has_cit = bool(row["citation_count"])
        if vtype in {"conference", "workshop", "conference/workshop"}:
            if has_ctier and has_cit:
                row["bibliometric_status"] = "verified"
            elif has_ctier or has_cit:
                row["bibliometric_status"] = "partial"
            else:
                row["bibliometric_status"] = "not_verified"
        else:
            if has_jif and has_cit:
                row["bibliometric_status"] = "verified"
            elif any((has_jif, has_cas, has_ctier, has_cit)):
                row["bibliometric_status"] = "partial"
            else:
                row["bibliometric_status"] = row["bibliometric_status"] or "not_verified"

        updated_rows.append(row)

    write_csv_rows(bib_path, CSV_SCHEMAS["bibliometrics.csv"], updated_rows)
    return {
        "bibliometrics_rows": len(updated_rows),
        "citations_enriched": citations_filled,
        "ccf_tiers_assigned": ccf_filled,
    }


def _first_author_surname(authors: str) -> str:
    if not authors:
        return ""
    first = re.split(r"[;]|(?:\band\b)", authors, maxsplit=1)[0].strip()
    if "," in first:
        return normalize_title(first.split(",", 1)[0])
    parts = first.split()
    return normalize_title(parts[-1]) if parts else ""


def _author_surnames_overlap(existing_authors: str, cand_authors: str) -> bool:
    s1 = _first_author_surname(existing_authors)
    if not s1 or not cand_authors:
        return True
    cand_norm = normalize_title(cand_authors)
    return s1 in cand_norm.split()


def _is_peer_reviewed_candidate(cand: dict[str, object]) -> bool:
    if cand.get("is_retracted"):
        return False
    dt = str(cand.get("document_type") or "").strip().lower()
    if dt not in {"conference paper", "journal paper", "book chapter"}:
        return False
    venue = str(cand.get("venue") or "").strip()
    doi = normalize_doi(str(cand.get("doi") or "")).lower()
    has_peer_venue = bool(venue) and venue.lower() != "arxiv"
    has_pub_doi = bool(doi) and not doi.startswith("10.48550/arxiv.")
    return has_peer_venue or has_pub_doi


def upgrade_project_preprints(
    project: Path,
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
    dry_run: bool = False,
    only_kept: bool = False,
    record_ids: set[str] | None = None,
    start_year: int | None = None,
    end_year: int | None = None,
) -> dict[str, object]:
    """Batch-check preprint rows in screening.csv against OpenAlex/Crossref and upgrade published versions in place."""
    sc_path = project / "screening.csv"
    screening = read_csv_rows(sc_path)
    oa_rate_limited = False
    checked = 0
    upgrades: list[dict[str, object]] = []

    for row in screening:
        rid = cell(row, "record_id")
        if record_ids and rid not in record_ids:
            continue
        if only_kept and cell(row, "final_decision") != "keep":
            continue
        dt = cell(row, "document_type").lower()
        venue = cell(row, "venue")
        doi = normalize_doi(cell(row, "doi"))
        is_preprint = dt == "preprint" or venue.lower() == "arxiv" or doi.lower().startswith("10.48550/arxiv.")
        if not is_preprint:
            continue
        title = cell(row, "title")
        if not title:
            continue
        checked += 1
        norm_t = normalize_title(title)
        authors = cell(row, "authors")

        best_cand: dict[str, object] | None = None
        best_sim = 0.0
        matched_via = ""

        # 1. OpenAlex title search
        if not oa_rate_limited:
            t_params = _oa_params({"search": title, "per-page": "5"}, mailto)
            st, body, _ = http_get_text(
                f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(t_params)}",
                headers=headers,
                timeout=timeout,
            )
            if st == 429:
                oa_rate_limited = True
            elif st == 200 and body:
                try:
                    works = json.loads(body).get("results") or []
                except json.JSONDecodeError:
                    works = []
                for w in works:
                    cand = parse_openalex_work(w)
                    if not cand or not _is_peer_reviewed_candidate(cand):
                        continue
                    sim = SequenceMatcher(None, norm_t, normalize_title(str(cand["title"]))).ratio()
                    if sim >= 0.92 and sim > best_sim and _author_surnames_overlap(authors, str(cand.get("authors") or "")):
                        best_cand = cand
                        best_sim = sim
                        matched_via = "OpenAlex"

        # 2. Crossref bibliographic fallback when OpenAlex had no peer-reviewed hit or hit 429
        if best_cand is None:
            cr_items, _, _ = search_crossref(
                title,
                start_year=None,
                end_year=None,
                max_results=5,
                sort_by="relevance",
                headers=headers,
                mailto=mailto,
                timeout=timeout,
            )
            for cand in cr_items:
                if not _is_peer_reviewed_candidate(cand):
                    continue
                sim = SequenceMatcher(None, norm_t, normalize_title(str(cand["title"]))).ratio()
                if sim >= 0.92 and sim > best_sim and _author_surnames_overlap(authors, str(cand.get("authors") or "")):
                    best_cand = cand
                    best_sim = sim
                    matched_via = "Crossref"

        if best_cand is None:
            continue

        old_venue = venue
        old_doi = cell(row, "doi")
        new_venue = str(best_cand.get("venue") or "").strip()
        new_dt = str(best_cand.get("document_type") or "").strip()
        new_year = str(best_cand.get("year") or "").strip()
        new_doi = normalize_doi(str(best_cand.get("doi") or ""))
        if new_doi.lower().startswith("10.48550/arxiv."):
            new_doi = ""
        new_url = str(best_cand.get("source_url") or "").strip()
        new_or = str(best_cand.get("openreview_id") or "").strip()

        outside_window = False
        if new_year.isdigit():
            yr_int = int(new_year)
            if (start_year is not None and yr_int < start_year) or (end_year is not None and yr_int > end_year):
                outside_window = True

        upgrades.append(
            {
                "record_id": cell(row, "record_id"),
                "matched_via": matched_via,
                "title_similarity": f"{best_sim:.3f}",
                "old_venue": old_venue,
                "new_venue": new_venue,
                "new_document_type": new_dt,
                "new_year": new_year,
                "old_doi": old_doi,
                "new_doi": new_doi,
                "outside_window": outside_window,
            }
        )

        if not dry_run:
            ax_existing, _ = extract_arxiv_and_openreview(old_doi, cell(row, "source_url"), cell(row, "arxiv_id"), "")
            if ax_existing and not cell(row, "arxiv_id"):
                row["arxiv_id"] = base_arxiv_id(ax_existing)
            if new_venue:
                row["venue"] = new_venue
            if new_dt:
                row["document_type"] = new_dt
            if new_year:
                row["year"] = new_year
            row["doi"] = new_doi
            if new_or and not cell(row, "openreview_id"):
                row["openreview_id"] = new_or
            if new_url:
                row["source_url"] = new_url
            note = "upgraded via --upgrade-preprints"
            if note not in cell(row, "candidate_source"):
                row["candidate_source"] = f"{cell(row, 'candidate_source')}; {note}".strip("; ")

    if upgrades and not dry_run:
        write_csv_rows(sc_path, CSV_SCHEMAS["screening.csv"], screening)

    return {
        "dry_run": dry_run,
        "checked_preprints": checked,
        "upgraded_count": len(upgrades),
        "upgrades": upgrades,
    }


def run_co_citation_expansion(
    screening: list[dict[str, str]],
    *,
    only_kept: bool,
    record_ids: set[str] | None,
    min_co_citations: int,
    start_year: int | None,
    end_year: int | None,
    max_results: int,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[list[dict[str, object]], int, int, str, str | None]:
    """Expand foundational papers co-cited by >= min_co_citations seeds in screening.csv."""
    seeds: list[dict[str, str]] = []
    for r in screening:
        rid = cell(r, "record_id")
        if not rid:
            continue
        if record_ids and rid not in record_ids:
            continue
        if only_kept and cell(r, "final_decision") != "keep":
            continue
        seeds.append(r)
    seeds = seeds[:25]
    if not seeds:
        return [], 0, 0, "OpenAlex Co-Citation Graph", "no_seed_records"

    ref_wid_counts: Counter[str] = Counter()
    ref_doi_counts: Counter[str] = Counter()
    seed_wids: set[str] = set()
    oa_failed = False

    for seed in seeds:
        rid = cell(seed, "record_id")
        if not oa_failed:
            work, err = resolve_seed_to_openalex_work(rid, screening, headers=headers, mailto=mailto, timeout=timeout)
            if work:
                wid = str(work.get("id") or "").rsplit("/", 1)[-1]
                if wid.startswith("W"):
                    seed_wids.add(wid)
                refs = {
                    r.rsplit("/", 1)[-1]
                    for r in (work.get("referenced_works") or [])
                    if isinstance(r, str) and r.rsplit("/", 1)[-1].startswith("W")
                }
                for rw in refs:
                    ref_wid_counts[rw] += 1
                continue
            if err and "429" in err:
                oa_failed = True

        seed_doi = normalize_doi(cell(seed, "doi"))
        if seed_doi and not seed_doi.lower().startswith("10.48550/arxiv."):
            cr_url = f"{CROSSREF_WORKS_URL}/{urllib.parse.quote(seed_doi, safe='')}"
            if mailto:
                cr_url += f"?{urllib.parse.urlencode({'mailto': mailto})}"
            st, body, _ = http_get_text(cr_url, headers=headers, timeout=timeout)
            if st == 200 and body:
                try:
                    msg = json.loads(body).get("message") or {}
                    ref_dois = {
                        fold_doi(str(ref.get("DOI") or ""))
                        for ref in (msg.get("reference") or [])
                        if isinstance(ref, dict) and ref.get("DOI")
                    }
                    for rd in ref_dois:
                        if rd:
                            ref_doi_counts[rd] += 1
                except json.JSONDecodeError:
                    pass

    items: list[dict[str, object]] = []
    threshold = max(1, min_co_citations)
    qualifying_wids = [
        wid for wid, cnt in ref_wid_counts.most_common() if cnt >= threshold and wid not in seed_wids
    ]
    if qualifying_wids:
        batch = qualifying_wids[: min(50, max(max_results * 2, 20))]
        filters = [f"openalex:{'|'.join(batch)}"]
        if start_year:
            filters.append(f"from_publication_date:{start_year}-01-01")
        if end_year:
            filters.append(f"to_publication_date:{end_year}-12-31")
        params = _oa_params(
            {"filter": ",".join(filters), "per-page": str(len(batch))},
            mailto,
        )
        st, body, err = http_get_text(f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}", headers=headers, timeout=timeout)
        if st == 200 and body:
            parsed_by_wid: dict[str, dict[str, object]] = {}
            for w in json.loads(body).get("results") or []:
                parsed = parse_openalex_work(w)
                if parsed and parsed.get("openalex_id"):
                    wid = str(parsed["openalex_id"]).rsplit("/", 1)[-1]
                    parsed_by_wid[wid] = parsed
            for wid in batch:
                if wid in parsed_by_wid:
                    items.append(parsed_by_wid[wid])
            return items[:max_results], len(seeds), len(qualifying_wids), "OpenAlex Co-Citation Graph", None
        return [], len(seeds), len(qualifying_wids), "OpenAlex Co-Citation Graph", err or f"HTTP {st}"

    qualifying_dois = [d for d, cnt in ref_doi_counts.most_common() if cnt >= threshold]
    if qualifying_dois:
        for d in qualifying_dois[:max_results]:
            cr_url = f"{CROSSREF_WORKS_URL}/{urllib.parse.quote(d, safe='')}"
            if mailto:
                cr_url += f"?{urllib.parse.urlencode({'mailto': mailto})}"
            st, body, _ = http_get_text(cr_url, headers=headers, timeout=timeout)
            if st == 200 and body:
                try:
                    msg = json.loads(body).get("message") or {}
                    parsed = parse_crossref_item(msg)
                    if parsed:
                        yr = str(parsed.get("year") or "")
                        if yr.isdigit():
                            if (start_year and int(yr) < start_year) or (end_year and int(yr) > end_year):
                                continue
                        items.append(parsed)
                except json.JSONDecodeError:
                    pass
        return items[:max_results], len(seeds), len(qualifying_dois), "Crossref Co-Citation Graph", None

    return [], len(seeds), 0, "OpenAlex Co-Citation Graph", None


def check_sentinel_dois(sentinel_expr: str, screening: list[dict[str, str]]) -> dict[str, object]:
    """Verify recall of user-supplied must-cite sentinel papers (ARISMA sentinel check)."""
    tokens = [tok.strip() for tok in (sentinel_expr or "").split(",") if tok.strip()]
    matched_items: list[dict[str, object]] = []
    missing_items: list[str] = []

    indexed_rows: list[dict[str, str]] = []
    for r in screening:
        rid = cell(r, "record_id")
        if not rid:
            continue
        indexed_rows.append(
            {
                "record_id": rid,
                "final_decision": cell(r, "final_decision"),
                "doi": fold_doi(cell(r, "doi")),
                "arxiv": base_arxiv_id(cell(r, "arxiv_id")),
                "openreview": cell(r, "openreview_id"),
                "cstr": extract_cstr_id(cell(r, "doi"), cell(r, "source_url")).lower(),
                "title": normalize_title(cell(r, "title")),
            }
        )

    for tok in tokens:
        tok_doi = fold_doi(tok)
        tok_ax = base_arxiv_id(tok) if (tok.lower().startswith("arxiv:") or ARXIV_ID_RE.fullmatch(tok) or "arxiv.org/" in tok.lower()) else ""
        if "arxiv.org/" in tok.lower():
            ax_ex, _ = extract_arxiv_and_openreview("", tok)
            tok_ax = base_arxiv_id(ax_ex)
        tok_cstr = extract_cstr_id(tok, tok).lower()
        tok_title = normalize_title(tok)
        hit_row: dict[str, str] | None = None
        matched_by = ""
        for idx_r in indexed_rows:
            if tok_doi and idx_r["doi"] and tok_doi == idx_r["doi"]:
                hit_row, matched_by = idx_r, "doi"
                break
            if tok_ax and idx_r["arxiv"] and tok_ax == idx_r["arxiv"]:
                hit_row, matched_by = idx_r, "arxiv_id"
                break
            if tok_cstr and idx_r["cstr"] and tok_cstr == idx_r["cstr"]:
                hit_row, matched_by = idx_r, "cstr"
                break
            if idx_r["openreview"] and tok == idx_r["openreview"]:
                hit_row, matched_by = idx_r, "openreview_id"
                break
            if len(tok_title) >= 12 and idx_r["title"] and SequenceMatcher(None, tok_title, idx_r["title"]).ratio() >= 0.90:
                hit_row, matched_by = idx_r, "title"
                break
        if hit_row:
            matched_items.append(
                {
                    "sentinel": tok,
                    "record_id": hit_row["record_id"],
                    "final_decision": hit_row["final_decision"],
                    "matched_by": matched_by,
                }
            )
        else:
            missing_items.append(tok)

    total = len(tokens)
    matched = len(matched_items)
    return {
        "total": total,
        "matched": matched,
        "missing": len(missing_items),
        "recall_rate": round(matched / total, 4) if total > 0 else 1.0,
        "matched_items": matched_items,
        "missing_items": missing_items,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    install_loopback_no_proxy()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review v3.0 project directory")
    parser.add_argument("--query", default=None, help="Keyword search query string")
    parser.add_argument(
        "--sources",
        default="openalex,arxiv",
        help="Comma-separated sources for --query: openalex,arxiv,crossref,s2 (default: openalex,arxiv; auto-falls back to crossref on OpenAlex 429)",
    )
    parser.add_argument(
        "--snowball-from",
        default=None,
        help="Comma-separated seed DOIs, arXiv IDs, OpenAlex W-IDs, or screening record_ids (e.g. R01)",
    )
    parser.add_argument(
        "--direction",
        default="both",
        choices=["both", "backward", "forward"],
        help="Snowball traversal direction (default: both)",
    )
    parser.add_argument(
        "--co-citation",
        action="store_true",
        help="Expand foundational papers co-cited by >= --min-co-citations seeds in screening.csv (logs search_method='co_citation')",
    )
    parser.add_argument(
        "--min-co-citations",
        type=int,
        default=2,
        help="Minimum co-citation count across seeds for --co-citation expansion (default: 2)",
    )
    parser.add_argument(
        "--sentinel-dois",
        default=None,
        help="Comma-separated must-cite sentinel DOIs, arXiv IDs, OpenReview IDs, or titles for ARISMA recall checking",
    )
    parser.add_argument(
        "--fail-on-missing-sentinels",
        action="store_true",
        help="Exit non-zero if any paper in --sentinel-dois is missing from screening.csv",
    )
    parser.add_argument(
        "--upgrade-preprints",
        action="store_true",
        help="Batch-check preprint rows in screening.csv against OpenAlex/Crossref and upgrade published versions in place",
    )
    parser.add_argument(
        "--only-kept",
        action="store_true",
        help="Limit --upgrade-preprints or --co-citation to screening.csv rows with final_decision='keep'",
    )
    parser.add_argument(
        "--records",
        default=None,
        help="Comma-separated record_ids to target during --upgrade-preprints or --co-citation (e.g. R01,R15)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview --upgrade-preprints matches without modifying screening.csv",
    )
    parser.add_argument(
        "--enrich-bibliometrics",
        action="store_true",
        help="Auto-populate bibliometrics.csv for kept studies with OpenAlex citation counts and CCF tiers",
    )
    parser.add_argument("--start-year", type=int, default=None, help="Override metadata start_year filter")
    parser.add_argument("--end-year", type=int, default=None, help="Override metadata end_year filter")
    parser.add_argument("--max-results", type=int, default=20, help="Max results per source/snowball query (default: 20)")
    parser.add_argument("--sort", default="relevance", choices=["relevance", "citations"])
    parser.add_argument("--mailto", default=None, help="Polite-pool email for OpenAlex/Crossref API")
    parser.add_argument("--timeout", type=float, default=25.0, help="Per-request HTTP timeout in seconds (default: 25.0)")
    args = parser.parse_args(argv)

    if not any(
        (
            args.query,
            args.snowball_from,
            args.co_citation,
            args.sentinel_dois,
            args.upgrade_preprints,
            args.enrich_bibliometrics,
        )
    ):
        raise SystemExit(
            "Specify at least one action: --query, --snowball-from, --co-citation, --sentinel-dois, "
            "--upgrade-preprints, or --enrich-bibliometrics"
        )

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    meta_path = project / "metadata.json"
    metadata: dict = {}
    if meta_path.exists():
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))

    start_year = args.start_year if args.start_year is not None else metadata.get("start_year")
    end_year = args.end_year if args.end_year is not None else metadata.get("end_year")
    search_mode = metadata.get("search_mode", "targeted")

    s2_key = os.environ.get("S2_API_KEY")
    headers = build_headers(mailto=args.mailto, s2_api_key=s2_key)

    sc_path = project / "screening.csv"
    sl_path = project / "search_log.csv"
    screening = read_csv_rows(sc_path)
    search_log = read_csv_rows(sl_path)
    deduper = CandidateDeduplicator(screening)

    today = date.today().isoformat()
    actions_report: list[dict[str, object]] = []
    total_added = 0

    if args.query:
        sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
        for src in sources:
            qid = next_search_id(search_log)
            if src == "openalex":
                items, hits, err = search_openalex(
                    args.query,
                    start_year=start_year,
                    end_year=end_year,
                    max_results=args.max_results,
                    sort_by=args.sort,
                    headers=headers,
                    mailto=args.mailto,
                    timeout=args.timeout,
                )
                src_label = "OpenAlex API"
                if err and "429" in err and "crossref" not in sources:
                    cr_items, cr_hits, cr_err = search_crossref(
                        args.query,
                        start_year=start_year,
                        end_year=end_year,
                        max_results=args.max_results,
                        sort_by=args.sort,
                        headers=headers,
                        mailto=args.mailto,
                        timeout=args.timeout,
                    )
                    if not cr_err:
                        items, hits, err = cr_items, cr_hits, None
                        src_label = "Crossref API (OpenAlex 429 fallback)"
            elif src == "crossref":
                items, hits, err = search_crossref(
                    args.query,
                    start_year=start_year,
                    end_year=end_year,
                    max_results=args.max_results,
                    sort_by=args.sort,
                    headers=headers,
                    mailto=args.mailto,
                    timeout=args.timeout,
                )
                src_label = "Crossref API"
            elif src == "arxiv":
                items, hits, err = search_arxiv(
                    args.query,
                    start_year=start_year,
                    end_year=end_year,
                    max_results=args.max_results,
                    headers=headers,
                    timeout=args.timeout,
                )
                src_label = "arXiv Atom API"
            elif src in {"s2", "semanticscholar", "semantic-scholar"}:
                items, hits, err = search_semantic_scholar(
                    args.query,
                    start_year=start_year,
                    end_year=end_year,
                    max_results=args.max_results,
                    headers=headers,
                    timeout=args.timeout,
                )
                src_label = "Semantic Scholar API"
            else:
                raise SystemExit(f"Unsupported --sources entry '{src}' (allowed: openalex, arxiv, crossref, s2)")

            added_ids = append_candidates(items, screening, deduper, search_id=qid, source_label=src_label)
            total_added += len(added_ids)
            q_row = {f: "" for f in CSV_SCHEMAS["search_log.csv"]}
            q_row.update(
                {
                    "search_id": qid,
                    "search_mode": search_mode,
                    "search_method": "keyword_search",
                    "source": src_label,
                    "query_or_seed": args.query,
                    "search_date": today,
                    "start_year": str(start_year or ""),
                    "end_year": str(end_year or ""),
                    "filters": f"years={start_year}-{end_year}; sort={args.sort}",
                    "hit_count": str(hits) if hits is not None else "",
                    "records_exported_or_added": ", ".join(added_ids) if added_ids else "none",
                    "stopping_rule_note": f"Top {args.max_results} ranked results deduplicated into screening.csv.",
                    "notes": f"Error/fallback: {err}" if err else f"Fetched {len(items)} items, added {len(added_ids)} unique.",
                }
            )
            search_log.append(q_row)
            actions_report.append({"search_id": qid, "source": src_label, "fetched": len(items), "added": len(added_ids), "error": err})

    if args.snowball_from:
        sc_by_id = {cell(r, "record_id"): r for r in screening if cell(r, "record_id")}
        seeds = [s.strip() for s in args.snowball_from.split(",") if s.strip()]
        for seed in seeds:
            seed_work, err = resolve_seed_to_openalex_work(
                seed, screening, headers=headers, mailto=args.mailto, timeout=args.timeout
            )
            if not seed_work:
                # Fallback to Crossref backward reference graph when OpenAlex is rate-limited and seed has a DOI
                seed_doi = cell(sc_by_id[seed], "doi") if seed in sc_by_id else (seed if (seed.startswith("10.") or "doi.org/" in seed.lower()) else "")
                if seed_doi and args.direction in {"both", "backward"}:
                    cr_title, cr_items, cr_total, cr_err = snowball_crossref_backward(
                        seed_doi,
                        start_year=start_year,
                        end_year=end_year,
                        max_results=args.max_results,
                        headers=headers,
                        mailto=args.mailto,
                        timeout=args.timeout,
                    )
                    if not cr_err:
                        qid = next_search_id(search_log)
                        added_ids = append_candidates(
                            cr_items,
                            screening,
                            deduper,
                            search_id=qid,
                            source_label="Crossref backward_snowball",
                        )
                        total_added += len(added_ids)
                        q_row = {f: "" for f in CSV_SCHEMAS["search_log.csv"]}
                        q_row.update(
                            {
                                "search_id": qid,
                                "search_mode": search_mode,
                                "search_method": "backward_snowball",
                                "source": "Crossref Reference Graph (OpenAlex fallback)",
                                "query_or_seed": f"Seed: {seed} ({cr_title[:80]})",
                                "search_date": today,
                                "start_year": str(start_year or ""),
                                "end_year": str(end_year or ""),
                                "filters": f"direction=backward; years={start_year}-{end_year}",
                                "hit_count": str(cr_total),
                                "records_exported_or_added": ", ".join(added_ids) if added_ids else "none",
                                "stopping_rule_note": f"Top {args.max_results} citation-ranked backward references deduplicated.",
                                "notes": f"Added {len(added_ids)} unique candidates via Crossref reference graph.",
                            }
                        )
                        search_log.append(q_row)
                        actions_report.append({"search_id": qid, "seed": seed, "direction": "backward", "source": "Crossref", "added": len(added_ids)})
                        continue
                actions_report.append({"seed": seed, "added": 0, "error": err or "seed_not_found"})
                continue
            seed_title = (seed_work.get("display_name") or seed).strip()
            seed_doi_resolved = (
                normalize_doi(seed_work.get("doi") or "")
                or (cell(sc_by_id[seed], "doi") if seed in sc_by_id else "")
                or (normalize_doi(seed) if (seed.startswith("10.") or "doi.org/" in seed.lower()) else "")
            )
            sb_map = snowball_openalex(
                seed_work,
                direction=args.direction,
                start_year=start_year,
                end_year=end_year,
                max_results=args.max_results,
                headers=headers,
                mailto=args.mailto,
                timeout=args.timeout,
            )
            for dir_key, (items, total_edges, dir_err) in sb_map.items():
                qid = next_search_id(search_log)
                method_val = "backward_snowball" if dir_key == "backward" else "forward_snowball"
                src_graph_label = "OpenAlex Citation Graph"
                if dir_key == "backward" and dir_err and "429" in dir_err and seed_doi_resolved:
                    _, cr_items, cr_total, cr_err = snowball_crossref_backward(
                        seed_doi_resolved,
                        start_year=start_year,
                        end_year=end_year,
                        max_results=args.max_results,
                        headers=headers,
                        mailto=args.mailto,
                        timeout=args.timeout,
                    )
                    if not cr_err:
                        items, total_edges, dir_err = cr_items, cr_total, None
                        src_graph_label = "Crossref Reference Graph (OpenAlex 429 fallback)"
                added_ids = append_candidates(items, screening, deduper, search_id=qid, source_label=f"{src_graph_label.split()[0]} {method_val}")
                total_added += len(added_ids)
                q_row = {f: "" for f in CSV_SCHEMAS["search_log.csv"]}
                q_row.update(
                    {
                        "search_id": qid,
                        "search_mode": search_mode,
                        "search_method": method_val,
                        "source": src_graph_label,
                        "query_or_seed": f"Seed: {seed} ({seed_title[:80]})",
                        "search_date": today,
                        "start_year": str(start_year or ""),
                        "end_year": str(end_year or ""),
                        "filters": f"direction={dir_key}; years={start_year}-{end_year}",
                        "hit_count": str(total_edges),
                        "records_exported_or_added": ", ".join(added_ids) if added_ids else "none",
                        "stopping_rule_note": f"Top {args.max_results} citation-ranked {dir_key} neighbors deduplicated.",
                        "notes": f"Rate-limited/error: {dir_err}" if dir_err else f"Added {len(added_ids)} unique candidates.",
                    }
                )
                search_log.append(q_row)
                actions_report.append({"search_id": qid, "seed": seed, "direction": dir_key, "source": src_graph_label, "added": len(added_ids), "error": dir_err})

    if args.co_citation:
        target_rids = {tok.strip() for tok in (args.records or "").split(",") if tok.strip()} or None
        co_items, n_seeds, n_qualifying, co_source, co_err = run_co_citation_expansion(
            screening,
            only_kept=args.only_kept,
            record_ids=target_rids,
            min_co_citations=args.min_co_citations,
            start_year=start_year,
            end_year=end_year,
            max_results=args.max_results,
            headers=headers,
            mailto=args.mailto,
            timeout=args.timeout,
        )
        qid = next_search_id(search_log)
        added_ids = append_candidates(co_items, screening, deduper, search_id=qid, source_label=co_source)
        total_added += len(added_ids)
        q_row = {f: "" for f in CSV_SCHEMAS["search_log.csv"]}
        q_row.update(
            {
                "search_id": qid,
                "search_mode": search_mode,
                "search_method": "co_citation",
                "source": co_source,
                "query_or_seed": f"Co-citation expansion across {n_seeds} screening seed(s) (min_co_citations={args.min_co_citations})",
                "search_date": today,
                "start_year": str(start_year or ""),
                "end_year": str(end_year or ""),
                "filters": f"min_co_citations={args.min_co_citations}; years={start_year}-{end_year}",
                "hit_count": str(n_qualifying),
                "records_exported_or_added": ", ".join(added_ids) if added_ids else "none",
                "stopping_rule_note": f"Top {args.max_results} co-cited foundational works deduplicated.",
                "notes": f"Error: {co_err}" if co_err else f"Added {len(added_ids)} unique co-cited candidates.",
            }
        )
        search_log.append(q_row)
        actions_report.append(
            {
                "search_id": qid,
                "method": "co_citation",
                "source": co_source,
                "seeds": n_seeds,
                "qualifying": n_qualifying,
                "added": len(added_ids),
                "error": co_err,
            }
        )

    if args.query or args.snowball_from or args.co_citation:
        write_csv_rows(sc_path, CSV_SCHEMAS["screening.csv"], screening, project_dir=project)
        write_csv_rows(sl_path, CSV_SCHEMAS["search_log.csv"], search_log, project_dir=project)
        if meta_path.exists():
            metadata["candidate_count"] = len(screening)
            metadata["keep_count"] = sum(1 for r in screening if cell(r, "final_decision") == "keep")
            metadata["exclude_count"] = sum(1 for r in screening if cell(r, "final_decision") == "exclude")
            atomic_write_json(meta_path, metadata, project_dir=project, caller="lit_search.py")

    upgrade_summary: dict[str, object] | None = None
    if args.upgrade_preprints:
        target_rids = {tok.strip() for tok in (args.records or "").split(",") if tok.strip()} or None
        upgrade_summary = upgrade_project_preprints(
            project,
            headers=headers,
            mailto=args.mailto,
            timeout=args.timeout,
            dry_run=args.dry_run,
            only_kept=args.only_kept,
            record_ids=target_rids,
            start_year=start_year,
            end_year=end_year,
        )

    bib_summary: dict[str, int] | None = None
    if args.enrich_bibliometrics:
        bib_summary = enrich_project_bibliometrics(
            project, headers=headers, mailto=args.mailto, timeout=args.timeout
        )

    sentinel_summary: dict[str, object] | None = None
    if args.sentinel_dois:
        sentinel_summary = check_sentinel_dois(args.sentinel_dois, screening)

    if not args.dry_run and any((args.query, args.snowball_from, args.co_citation, args.upgrade_preprints, args.enrich_bibliometrics)):
        record_verification_tool(meta_path, "lit_search.py")
    output = {
        "project_dir": str(project),
        "candidates_added": total_added,
        "total_screening_rows": len(screening),
        "searches": actions_report,
        "preprint_upgrades": upgrade_summary,
        "bibliometrics": bib_summary,
        "sentinel_check": sentinel_summary,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if args.fail_on_missing_sentinels and sentinel_summary and int(sentinel_summary["missing"]) > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
