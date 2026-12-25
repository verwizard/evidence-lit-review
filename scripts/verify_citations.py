#!/usr/bin/env python3
"""Verify bibliographic records in an evidence-lit-review project against Crossref, OpenAlex, arXiv, and OpenReview."""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_json, install_loopback_no_proxy, read_csv_rows
    from schema import extract_arxiv_and_openreview, extract_cstr_id, fold_doi, record_verification_tool
except ImportError:  # pragma: no cover - supports python -m scripts.verify_citations
    from .atomic_io import atomic_write_json, install_loopback_no_proxy, read_csv_rows
    from .schema import extract_arxiv_and_openreview, extract_cstr_id, fold_doi, record_verification_tool

CROSSREF_WORKS_URL = "https://api.crossref.org/works/"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
ARXIV_API_URL = "https://export.arxiv.org/api/query"
OPENREVIEW_API2_URL = "https://api2.openreview.net/notes?id="
DOI_ORG_BASE_URL = "https://doi.org/"
DOI_HANDLE_API_URL = "https://doi.org/api/handles/"
CSTR_BASE_URL = "https://www.cstr.cn/"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+/[0-9]{7}(?:v\d+)?)$", re.IGNORECASE)
ARXIV_URL_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+/[0-9]{7}(?:v\d+)?)", re.IGNORECASE)
WITHDRAWN_RE = re.compile(r"\bwithdrawn\b|\bretracted\b", re.IGNORECASE)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BOT_TITLE_RE = re.compile(
    r"^(?:just\s+a\s+moment|attention\s+required|access\s+denied|403\s+forbidden|404\s+not\s+found|error|cloudflare|captcha|安全验证|访问受限)$",
    re.IGNORECASE,
)


def cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def normalize_text(text: str) -> str:
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch)
    )
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", " ", folded.lower())).strip()


def title_similarity(claimed: str, observed: str) -> float:
    if not claimed or not observed:
        return 0.0
    return round(SequenceMatcher(None, normalize_text(claimed), normalize_text(observed)).ratio(), 3)


def normalize_doi(doi: str) -> str:
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE)
    return cleaned.strip()


def extract_arxiv_id(doi: str, url: str, explicit_arxiv: str = "") -> str | None:
    cleaned_explicit = re.sub(r"^arxiv:", "", (explicit_arxiv or "").strip(), flags=re.IGNORECASE).strip()
    if cleaned_explicit:
        return cleaned_explicit
    norm_doi = normalize_doi(doi)
    m = ARXIV_DOI_RE.match(norm_doi)
    if m:
        return m.group(1)
    m = ARXIV_URL_RE.search(url or "")
    if m:
        return m.group(1)
    return None


def first_author_surname(authors: str) -> str:
    if not authors:
        return ""
    first = re.split(r"[;、，]|(?:\band\b)", authors, maxsplit=1)[0].strip()
    if not first:
        return ""
    if CJK_RE.search(first) and " " not in first and "," not in first:
        return normalize_text(first)
    if "," in first:
        return normalize_text(first.split(",", 1)[0])
    parts = first.split()
    return normalize_text(parts[-1]) if parts else ""


def build_headers(mailto: str | None) -> dict[str, str]:
    contact = f" (mailto:{mailto})" if mailto else ""
    return {
        "User-Agent": f"evidence-lit-review-citation-verifier/3.3.0{contact}",
        "Accept": "application/json, application/atom+xml;q=0.9, */*;q=0.8",
    }


def http_get_text(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 15.0,
    max_retries: int = 2,
    backoff_base: float = 0.8,
) -> tuple[int | None, str | None, str | None]:
    """Perform an HTTP GET with polite retry/backoff on 429 and transient 5xx responses."""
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
                return 404, None, None
            last_err = f"HTTP {status}: {exc.reason}"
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


def _parse_crossref_item(msg: dict, fallback_doi: str = "") -> dict | None:
    if not isinstance(msg, dict):
        return None
    titles = msg.get("title") or []
    matched_title = re.sub(r"\s+", " ", html.unescape(str(titles[0] if titles else ""))).strip()
    date_parts = (
        msg.get("published", {}).get("date-parts")
        or msg.get("published-print", {}).get("date-parts")
        or msg.get("published-online", {}).get("date-parts")
        or msg.get("issued", {}).get("date-parts")
        or [[None]]
    )
    matched_year = str(date_parts[0][0]) if date_parts and date_parts[0] and date_parts[0][0] else ""
    authors_list = msg.get("author") or []
    surnames = {normalize_text(a.get("family", "")) for a in authors_list if isinstance(a, dict) and a.get("family")}

    retracted = False
    for upd in msg.get("update-to") or []:
        if isinstance(upd, dict) and "retract" in str(upd.get("type", "")).lower():
            retracted = True
    if "retracted" in matched_title.lower():
        retracted = True

    return {
        "source": "Crossref",
        "matched_title": matched_title,
        "matched_year": matched_year,
        "matched_doi": msg.get("DOI", fallback_doi),
        "surnames": surnames,
        "is_retracted": retracted,
        "cited_by_count": msg.get("is-referenced-by-count"),
        "oa_url": None,
    }


def lookup_crossref_doi(
    doi: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict | None, str | None]:
    url = CROSSREF_WORKS_URL + urllib.parse.quote(doi, safe="")
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if status == 404:
        return None, "not_found"
    if err or not body:
        return None, err or "empty_response"
    try:
        payload = json.loads(body)
        msg = payload.get("message")
        if not isinstance(msg, dict):
            return None, "unexpected_payload"
    except json.JSONDecodeError as exc:
        return None, f"json_error: {exc}"

    return _parse_crossref_item(msg, fallback_doi=doi), None


def lookup_crossref_title(
    title: str,
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[dict | None, str | None]:
    params: dict[str, str] = {"query.bibliographic": title, "rows": "3"}
    if mailto:
        params["mailto"] = mailto
    url = f"{CROSSREF_WORKS_URL.rstrip('/')}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if status == 404:
        return None, "not_found"
    if err or not body or status != 200:
        return None, err or f"HTTP {status}"
    try:
        items = (json.loads(body).get("message") or {}).get("items") or []
    except json.JSONDecodeError as exc:
        return None, f"json_error: {exc}"
    parsed_items = [p for raw in items if (p := _parse_crossref_item(raw)) and p.get("matched_title")]
    if not parsed_items:
        return None, "not_found"
    best = max(parsed_items, key=lambda item: title_similarity(title, item["matched_title"]))
    return best, None


def lookup_openalex_batch_dois(
    dois: list[str],
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[dict[str, dict], str | None]:
    """Batch-fetch up to 50 DOIs per OpenAlex request to minimize API calls."""
    by_doi: dict[str, dict] = {}
    if not dois:
        return by_doi, None

    chunk_size = 50
    for idx in range(0, len(dois), chunk_size):
        chunk = dois[idx : idx + chunk_size]
        filter_val = "|".join(f"https://doi.org/{d}" for d in chunk)
        params = {
            "filter": f"doi:{filter_val}",
            "per-page": str(len(chunk)),
        }
        if mailto:
            params["mailto"] = mailto
        url = f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}"
        status, body, err = http_get_text(url, headers=headers, timeout=timeout)
        if err or not body or status != 200:
            return by_doi, err or f"HTTP {status}"
        try:
            results = json.loads(body).get("results") or []
        except json.JSONDecodeError as exc:
            return by_doi, f"json_error: {exc}"
        for work in results:
            parsed = _parse_openalex_work(work)
            if parsed and parsed["matched_doi"]:
                by_doi[normalize_doi(parsed["matched_doi"]).lower()] = parsed
    return by_doi, None


def lookup_openalex_title(
    title: str,
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[dict | None, str | None]:
    params = {"search": title, "per-page": "5"}
    if mailto:
        params["mailto"] = mailto
    url = f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return None, err or f"HTTP {status}"
    try:
        results = json.loads(body).get("results") or []
    except json.JSONDecodeError as exc:
        return None, f"json_error: {exc}"
    if not results:
        return None, "not_found"
    parsed_items = [_parse_openalex_work(w) for w in results]
    parsed_items = [p for p in parsed_items if p]
    if not parsed_items:
        return None, "not_found"
    best = max(parsed_items, key=lambda item: title_similarity(title, item["matched_title"]))
    return best, None


def _parse_openalex_work(work: dict) -> dict | None:
    if not isinstance(work, dict):
        return None
    matched_title = re.sub(r"\s+", " ", html.unescape(work.get("display_name") or work.get("title") or "")).strip()
    matched_year = str(work.get("publication_year") or "")
    matched_doi = normalize_doi(work.get("doi") or "")
    surnames: set[str] = set()
    for auth in work.get("authorships") or []:
        if isinstance(auth, dict):
            name = (auth.get("author") or {}).get("display_name") or ""
            parts = name.strip().split()
            if parts:
                surnames.add(normalize_text(parts[-1]))
    oa_info = work.get("open_access") or {}
    return {
        "source": "OpenAlex",
        "matched_title": matched_title,
        "matched_year": matched_year,
        "matched_doi": matched_doi,
        "openalex_id": work.get("id") or "",
        "surnames": surnames,
        "is_retracted": bool(work.get("is_retracted")),
        "cited_by_count": work.get("cited_by_count"),
        "oa_url": oa_info.get("oa_url"),
    }


def lookup_arxiv_id(
    arxiv_id: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict | None, str | None]:
    url = f"{ARXIV_API_URL}?id_list={urllib.parse.quote(arxiv_id)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return None, err or f"HTTP {status}"
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        return None, f"xml_error: {exc}"
    entry = root.find("atom:entry", ATOM_NS)
    if entry is None:
        return None, "not_found"
    title_el = entry.find("atom:title", ATOM_NS)
    matched_title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
    if not matched_title or matched_title.lower() == "error":
        return None, "not_found"
    pub_el = entry.find("atom:published", ATOM_NS)
    matched_year = (pub_el.text or "")[:4] if pub_el is not None else ""
    summary_el = entry.find("atom:summary", ATOM_NS)
    comment_el = entry.find("arxiv:comment", ATOM_NS)
    combined_note = " ".join(
        el.text or "" for el in (summary_el, comment_el) if el is not None
    )
    surnames: set[str] = set()
    for auth in entry.findall("atom:author", ATOM_NS):
        name_el = auth.find("atom:name", ATOM_NS)
        if name_el is not None and name_el.text:
            parts = name_el.text.strip().split()
            if parts:
                surnames.add(normalize_text(parts[-1]))
    return {
        "source": "arXiv",
        "matched_title": matched_title,
        "matched_year": matched_year,
        "matched_doi": f"10.48550/arXiv.{arxiv_id}",
        "surnames": surnames,
        "is_retracted": bool(WITHDRAWN_RE.search(combined_note)),
        "cited_by_count": None,
        "oa_url": f"https://arxiv.org/abs/{arxiv_id}",
    }, None


def lookup_openreview_id(
    openreview_id: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict | None, str | None]:
    url = OPENREVIEW_API2_URL + urllib.parse.quote(openreview_id.strip(), safe="")
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if status == 404:
        return None, "not_found"
    if err or not body or status != 200:
        return None, err or f"HTTP {status}"
    try:
        notes = json.loads(body).get("notes") or []
    except json.JSONDecodeError as exc:
        return None, f"json_error: {exc}"
    if not notes or not isinstance(notes[0], dict):
        return None, "not_found"
    note = notes[0]
    content = note.get("content") or {}

    def _unwrap(val: object) -> object:
        return val.get("value") if isinstance(val, dict) and "value" in val else val

    matched_title = str(_unwrap(content.get("title")) or "").strip()
    if not matched_title:
        return None, "not_found"
    raw_authors = _unwrap(content.get("authors")) or []
    surnames: set[str] = set()
    if isinstance(raw_authors, list):
        for name in raw_authors:
            parts = str(name).strip().split()
            if parts:
                surnames.add(normalize_text(parts[-1]))
    venue_str = str(_unwrap(content.get("venue")) or "")
    yr_match = re.search(r"\b(20\d{2})\b", venue_str)
    matched_year = yr_match.group(1) if yr_match else ""
    is_retracted = bool(WITHDRAWN_RE.search(venue_str))
    return {
        "source": "OpenReview",
        "matched_title": matched_title,
        "matched_year": matched_year,
        "matched_doi": "",
        "surnames": surnames,
        "is_retracted": is_retracted,
        "cited_by_count": None,
        "oa_url": f"https://openreview.net/forum?id={openreview_id}",
    }, None


def _extract_html_meta(body: str, names: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for meta_tag in re.findall(r"<meta\b[^>]+>", body or "", flags=re.IGNORECASE):
        nm = re.search(r'\b(?:name|property)\s*=\s*["\']([^"\']+)["\']', meta_tag, flags=re.IGNORECASE)
        ct = re.search(r'\bcontent\s*=\s*["\']([^"\']+)["\']', meta_tag, flags=re.IGNORECASE)
        if nm and ct and nm.group(1).strip().lower() in names:
            val = re.sub(r"\s+", " ", html.unescape(ct.group(1))).strip()
            if val:
                found.append(val)
    return found


def _parse_landing_html_metadata(body: str, *, source: str, doi_or_pid: str, url: str) -> dict | None:
    titles = _extract_html_meta(body, ("citation_title", "dc.title", "og:title", "title"))
    matched_title = titles[0] if titles else ""
    if not matched_title:
        tm = re.search(r"<title[^>]*>(.*?)</title>", body or "", flags=re.IGNORECASE | re.DOTALL)
        if tm:
            raw_t = re.sub(r"\s+", " ", html.unescape(tm.group(1))).strip()
            # Trim common portal suffixes like " - 中国知网" or " | CNKI"
            raw_t = re.sub(r"\s*[-|—–]\s*(?:中国知网|CNKI|万方数据|维普网|国家科技图书文献中心|CSTR).*$", "", raw_t, flags=re.IGNORECASE).strip()
            matched_title = raw_t
    if not matched_title or BOT_TITLE_RE.match(matched_title):
        return None
    dates = _extract_html_meta(body, ("citation_publication_date", "citation_date", "dc.date", "article:published_time"))
    matched_year = ""
    for d in dates:
        ym = re.search(r"\b(19|20)\d{2}\b", d)
        if ym:
            matched_year = ym.group(0)
            break
    raw_authors = _extract_html_meta(body, ("citation_author", "dc.creator", "author"))
    surnames: set[str] = set()
    for a in raw_authors:
        for tok in re.split(r"[;、，]", a):
            sn = first_author_surname(tok.strip())
            if sn:
                surnames.add(sn)
    return {
        "source": source,
        "matched_title": matched_title,
        "matched_year": matched_year,
        "matched_doi": doi_or_pid,
        "surnames": surnames,
        "is_retracted": bool(WITHDRAWN_RE.search(matched_title)),
        "cited_by_count": None,
        "oa_url": url,
    }


def lookup_doi_org_handle(
    doi: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict | None, str | None]:
    """Fallback resolver for CNKI / non-Crossref DOIs via doi.org content negotiation and Handle API."""
    clean = normalize_doi(doi)
    if not clean:
        return None, "not_found"
    csl_headers = dict(headers)
    csl_headers["Accept"] = "application/vnd.citationstyles.csl+json;q=1.0, application/json;q=0.9, text/html;q=0.5"
    doi_url = DOI_ORG_BASE_URL + urllib.parse.quote(clean, safe="/")
    status, body, err = http_get_text(doi_url, headers=csl_headers, timeout=timeout)
    if status == 406:
        html_headers = dict(headers)
        html_headers["Accept"] = "text/html, application/xhtml+xml;q=0.9, */*;q=0.8"
        status, body, err = http_get_text(doi_url, headers=html_headers, timeout=timeout)
    if status == 200 and body:
        stripped = body.lstrip()
        if stripped.startswith("{"):
            try:
                csl = json.loads(stripped)
                if isinstance(csl, dict) and csl.get("title"):
                    raw_t = csl.get("title")
                    matched_title = re.sub(r"\s+", " ", html.unescape(str(raw_t[0] if isinstance(raw_t, list) else raw_t))).strip()
                    dp = (csl.get("issued") or {}).get("date-parts") or [[None]]
                    matched_year = str(dp[0][0]) if dp and dp[0] and dp[0][0] else ""
                    surnames: set[str] = set()
                    for a in csl.get("author") or []:
                        if isinstance(a, dict):
                            fam = a.get("family") or a.get("literal") or ""
                            sn = first_author_surname(str(fam))
                            if sn:
                                surnames.add(sn)
                    return {
                        "source": "doi.org CSL-JSON",
                        "matched_title": matched_title,
                        "matched_year": matched_year,
                        "matched_doi": str(csl.get("DOI") or clean),
                        "surnames": surnames,
                        "is_retracted": bool(WITHDRAWN_RE.search(matched_title)),
                        "cited_by_count": None,
                        "oa_url": str(csl.get("URL") or doi_url),
                    }, None
            except json.JSONDecodeError:
                pass
        parsed_html = _parse_landing_html_metadata(body, source="doi.org Landing", doi_or_pid=clean, url=doi_url)
        if parsed_html:
            return parsed_html, None

    # Handle API fallback (verifies DOI handle exists even when CNKI landing page is JS/login-gated)
    handle_url = DOI_HANDLE_API_URL + urllib.parse.quote(clean, safe="/")
    h_status, h_body, h_err = http_get_text(handle_url, headers=headers, timeout=timeout)
    if h_status == 200 and h_body:
        try:
            payload = json.loads(h_body)
        except json.JSONDecodeError:
            payload = {}
        if isinstance(payload, dict) and payload.get("responseCode") == 1:
            target_url = doi_url
            for val in payload.get("values") or []:
                if isinstance(val, dict) and str(val.get("type") or "").upper() == "URL":
                    data_obj = val.get("data")
                    if isinstance(data_obj, dict) and data_obj.get("value"):
                        target_url = str(data_obj["value"]).strip()
                        break
            return {
                "source": "doi.org Handle",
                "matched_title": "",
                "matched_year": "",
                "matched_doi": clean,
                "surnames": set(),
                "is_retracted": False,
                "cited_by_count": None,
                "oa_url": target_url,
                "handle_only": True,
            }, None
        if isinstance(payload, dict) and payload.get("responseCode") == 100:
            return None, "not_found"
    if status == 404 or h_status == 404:
        return None, "not_found"
    return None, h_err or err or "not_found"


def lookup_cstr_id(
    cstr_id: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict | None, str | None]:
    """Resolve Chinese CSTR persistent identifier via cstr.cn."""
    clean = (cstr_id or "").strip()
    if not clean:
        return None, "not_found"
    cstr_url = CSTR_BASE_URL + urllib.parse.quote(clean, safe="/._-")
    cstr_headers = dict(headers)
    cstr_headers["Accept"] = "application/json, text/html;q=0.9, */*;q=0.8"
    status, body, err = http_get_text(cstr_url, headers=cstr_headers, timeout=timeout)
    if status == 200 and body:
        stripped = body.lstrip()
        if stripped.startswith("{"):
            try:
                payload = json.loads(stripped)
                data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
                if isinstance(data, dict):
                    raw_t = data.get("title") or data.get("titleZh") or data.get("titleEn") or ""
                    if raw_t:
                        matched_title = re.sub(r"\s+", " ", html.unescape(str(raw_t))).strip()
                        yr_m = re.search(r"\b(19|20)\d{2}\b", str(data.get("publishDate") or data.get("year") or ""))
                        return {
                            "source": "CSTR",
                            "matched_title": matched_title,
                            "matched_year": yr_m.group(0) if yr_m else "",
                            "matched_doi": f"CSTR:{clean}",
                            "surnames": set(),
                            "is_retracted": bool(WITHDRAWN_RE.search(matched_title)),
                            "cited_by_count": None,
                            "oa_url": cstr_url,
                        }, None
            except json.JSONDecodeError:
                pass
        parsed_html = _parse_landing_html_metadata(body, source="CSTR", doi_or_pid=f"CSTR:{clean}", url=cstr_url)
        if parsed_html:
            return parsed_html, None
        return {
            "source": "CSTR",
            "matched_title": "",
            "matched_year": "",
            "matched_doi": f"CSTR:{clean}",
            "surnames": set(),
            "is_retracted": False,
            "cited_by_count": None,
            "oa_url": cstr_url,
            "handle_only": True,
        }, None
    if status == 404:
        return None, "not_found"
    return None, err or f"HTTP {status}"


def evaluate_match(
    record: dict[str, str],
    match: dict,
    *,
    similarity_threshold: float = 0.85,
) -> dict[str, object]:
    claimed_title = cell(record, "title")
    claimed_year = cell(record, "year")
    claimed_authors = cell(record, "authors")
    sim = title_similarity(claimed_title, match.get("matched_title") or "")
    surname = first_author_surname(claimed_authors)
    matched_surnames = match.get("surnames") or set()
    author_matched = (
        (not surname)
        or (not matched_surnames)
        or any(
            surname == s
            or s.endswith(f" {surname}")
            or (bool(CJK_RE.search(surname)) and (surname in s or s in surname))
            for s in matched_surnames
        )
    )

    if match.get("handle_only"):
        status = "handle_resolved_title_unverified"
        reason = (
            f"Persistent identifier handle resolved via {match['source']} ({match.get('oa_url') or ''}), "
            "but landing-page title metadata was not machine-readable (manual title spot-check recommended)."
        )
    elif match.get("is_retracted"):
        status = "retracted"
        reason = f"Record flagged as retracted/withdrawn by {match['source']}."
    elif sim < similarity_threshold:
        status = "title_mismatch_chimera"
        reason = (
            f"Title similarity ({sim:.3f}) below threshold ({similarity_threshold:.2f}); "
            "possible chimeric or mismatched citation."
        )
    elif claimed_year and match.get("matched_year") and abs(int(claimed_year) - int(match["matched_year"])) > 1 if (claimed_year.isdigit() and str(match.get("matched_year", "")).isdigit()) else False:
        status = "year_mismatch"
        reason = f"Claimed year {claimed_year} differs from {match['source']} year {match['matched_year']}."
    else:
        status = "verified"
        reason = f"Matched via {match['source']} (title_similarity={sim:.3f})."
        if not author_matched:
            reason += f" Warning: first-author surname '{surname}' not found in matched authors."

    return {
        "record_id": cell(record, "record_id"),
        "final_decision": cell(record, "final_decision"),
        "claimed_title": claimed_title,
        "claimed_year": claimed_year,
        "claimed_doi": cell(record, "doi"),
        "status": status,
        "source": match["source"],
        "title_similarity": sim,
        "first_author_matched": author_matched,
        "matched_title": match.get("matched_title") or "",
        "matched_year": match.get("matched_year") or "",
        "matched_doi": match.get("matched_doi") or "",
        "is_retracted": bool(match.get("is_retracted")),
        "cited_by_count": match.get("cited_by_count"),
        "oa_url": match.get("oa_url"),
        "reason": reason,
    }


def load_target_records(project: Path, *, include_excluded: bool) -> list[dict[str, str]]:
    screening_path = project / "screening.csv"
    ref_map_path = project / "reference_map.csv"
    records: list[dict[str, str]] = []
    if screening_path.exists():
        for row in read_csv_rows(screening_path):
            if include_excluded or cell(row, "final_decision") == "keep":
                records.append(row)
    elif ref_map_path.exists():
        for row in read_csv_rows(ref_map_path):
            row_copy = dict(row)
            row_copy.setdefault("final_decision", "keep")
            records.append(row_copy)
    return records


def verify_project(
    project: Path,
    *,
    mailto: str | None = None,
    include_excluded: bool = False,
    timeout: float = 15.0,
    similarity_threshold: float = 0.85,
) -> dict[str, object]:
    install_loopback_no_proxy()
    headers = build_headers(mailto)
    records = load_target_records(project, include_excluded=include_excluded)

    # Pre-fetch non-arXiv, non-CSTR publisher DOIs in batch from OpenAlex
    non_arxiv_dois = sorted(
        {
            normalize_doi(cell(r, "doi"))
            for r in records
            if cell(r, "doi")
            and not fold_doi(cell(r, "doi")).startswith("10.48550/arxiv.")
            and not cell(r, "doi").strip().lower().startswith("cstr:")
        }
    )
    oa_batch, _ = lookup_openalex_batch_dois(non_arxiv_dois, headers=headers, mailto=mailto, timeout=timeout)

    results: list[dict[str, object]] = []
    for rec in records:
        raw_doi = cell(rec, "doi")
        url = cell(rec, "source_url")
        title = cell(rec, "title")
        cstr_id = extract_cstr_id(raw_doi, url)
        doi = "" if raw_doi.lower().startswith("cstr:") else normalize_doi(raw_doi)
        folded_doi = fold_doi(doi)
        arxiv_id = extract_arxiv_id(doi, url, cell(rec, "arxiv_id"))
        _, openreview_id = extract_arxiv_and_openreview(doi, url, arxiv_id or "", cell(rec, "openreview_id"))
        has_publisher_doi = bool(doi) and not folded_doi.startswith("10.48550/arxiv.")

        match: dict | None = None
        last_err: str | None = None

        if has_publisher_doi:
            cr_match, cr_err = lookup_crossref_doi(doi, headers=headers, timeout=timeout)
            oa_cached = oa_batch.get(folded_doi)
            if cr_match:
                match = cr_match
                if oa_cached:
                    if oa_cached.get("is_retracted"):
                        match["is_retracted"] = True
                    if oa_cached.get("cited_by_count") is not None:
                        match["cited_by_count"] = oa_cached["cited_by_count"]
                    if oa_cached.get("oa_url"):
                        match["oa_url"] = oa_cached["oa_url"]
            elif oa_cached:
                match = oa_cached
            else:
                last_err = cr_err
                # CNKI / non-Crossref publisher DOI fallback via doi.org content negotiation & Handle API
                dh_match, dh_err = lookup_doi_org_handle(doi, headers=headers, timeout=timeout)
                if dh_match:
                    match = dh_match
                elif dh_err and dh_err != "not_found" and last_err in (None, "not_found"):
                    last_err = dh_err
                if not match and cr_err != "not_found":
                    if arxiv_id:
                        ax_match, ax_err = lookup_arxiv_id(arxiv_id, headers=headers, timeout=timeout)
                        if ax_match:
                            match = ax_match
                        elif ax_err:
                            last_err = ax_err
                    if not match and title:
                        oa_match, oa_err = lookup_openalex_title(title, headers=headers, mailto=mailto, timeout=timeout)
                        if oa_match:
                            match = oa_match
                        elif oa_err:
                            last_err = oa_err
        elif cstr_id:
            match, last_err = lookup_cstr_id(cstr_id, headers=headers, timeout=timeout)
            if (not match or match.get("handle_only")) and title:
                oa_match, _ = lookup_openalex_title(title, headers=headers, mailto=mailto, timeout=timeout)
                if oa_match and title_similarity(title, oa_match.get("matched_title") or "") >= similarity_threshold:
                    match = oa_match
                    last_err = None
        elif arxiv_id:
            match, last_err = lookup_arxiv_id(arxiv_id, headers=headers, timeout=timeout)
            if not match and title:
                oa_match, oa_err = lookup_openalex_title(title, headers=headers, mailto=mailto, timeout=timeout)
                if oa_match:
                    match = oa_match
                elif oa_err and oa_err != "not_found":
                    last_err = oa_err
        elif title:
            match, last_err = lookup_openalex_title(title, headers=headers, mailto=mailto, timeout=timeout)
            if not match or title_similarity(title, match.get("matched_title") or "") < similarity_threshold:
                cr_match, cr_err = lookup_crossref_title(title, headers=headers, mailto=mailto, timeout=timeout)
                if cr_match and (
                    not match
                    or title_similarity(title, cr_match.get("matched_title") or "")
                    > title_similarity(title, match.get("matched_title") or "")
                ):
                    match = cr_match
                    last_err = None
                elif not match and cr_err and cr_err != "not_found" and last_err in (None, "not_found"):
                    last_err = cr_err
            if (not match or title_similarity(title, match.get("matched_title") or "") < similarity_threshold) and openreview_id:
                or_match, or_err = lookup_openreview_id(openreview_id, headers=headers, timeout=timeout)
                if or_match:
                    match = or_match
                elif not match and or_err and or_err != "not_found":
                    last_err = or_err
        elif openreview_id:
            match, last_err = lookup_openreview_id(openreview_id, headers=headers, timeout=timeout)
        else:
            results.append(
                {
                    "record_id": cell(rec, "record_id"),
                    "final_decision": cell(rec, "final_decision"),
                    "claimed_title": "",
                    "claimed_year": cell(rec, "year"),
                    "claimed_doi": raw_doi,
                    "status": "not_found",
                    "source": None,
                    "title_similarity": 0.0,
                    "reason": "Record has neither DOI, CSTR, arXiv ID, OpenReview ID, nor title.",
                }
            )
            continue

        if match:
            results.append(evaluate_match(rec, match, similarity_threshold=similarity_threshold))
        else:
            is_not_found = last_err == "not_found"
            results.append(
                {
                    "record_id": cell(rec, "record_id"),
                    "final_decision": cell(rec, "final_decision"),
                    "claimed_title": title,
                    "claimed_year": cell(rec, "year"),
                    "claimed_doi": raw_doi,
                    "status": "not_found" if is_not_found else "network_error",
                    "source": None,
                    "title_similarity": 0.0,
                    "reason": "No matching bibliographic record found in Crossref/OpenAlex/doi.org/CSTR/arXiv."
                    if is_not_found
                    else f"Verification request failed: {last_err}",
                }
            )

    counts = {
        "total": len(results),
        "verified": sum(1 for r in results if r["status"] == "verified"),
        "handle_resolved_title_unverified": sum(1 for r in results if r["status"] == "handle_resolved_title_unverified"),
        "retracted": sum(1 for r in results if r["status"] == "retracted"),
        "title_mismatch_chimera": sum(1 for r in results if r["status"] == "title_mismatch_chimera"),
        "year_mismatch": sum(1 for r in results if r["status"] == "year_mismatch"),
        "not_found": sum(1 for r in results if r["status"] == "not_found"),
        "network_error": sum(1 for r in results if r["status"] == "network_error"),
    }
    hard_failures = counts["retracted"] + counts["title_mismatch_chimera"] + counts["not_found"]
    record_verification_tool(project / "metadata.json", "verify_citations.py")
    return {
        "project_dir": str(project),
        "verified_as_of": date.today().isoformat(),
        "include_excluded": include_excluded,
        "status": "pass" if hard_failures == 0 else "fail",
        "summary": counts,
        "records": results,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument("--mailto", default=None, help="Contact email for Crossref/OpenAlex polite pool headers")
    parser.add_argument(
        "--include-excluded",
        action="store_true",
        help="Verify excluded screening.csv candidates in addition to kept records",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Report path; defaults to citation_verification_report.json inside the project directory",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="Per-request HTTP timeout in seconds")
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=0.85,
        help="Minimum normalized title similarity required to avoid chimera mismatch (default: 0.85)",
    )
    parser.add_argument(
        "--fail-on-unverified",
        action="store_true",
        help="Exit non-zero on network_error, year_mismatch, or handle_resolved_title_unverified as well as retracted/not_found/chimera",
    )
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    report = verify_project(
        project,
        mailto=args.mailto,
        include_excluded=args.include_excluded,
        timeout=args.timeout,
        similarity_threshold=args.similarity_threshold,
    )
    report_path = (
        Path(args.output).expanduser().resolve()
        if args.output
        else project / "citation_verification_report.json"
    )
    atomic_write_json(report_path, report, project_dir=project if report_path.parent == project else None, caller="verify_citations.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    summary = report["summary"]
    hard_fail = summary["retracted"] + summary["title_mismatch_chimera"] + summary["not_found"]
    if hard_fail > 0:
        return 1
    if args.fail_on_unverified and (
        summary["network_error"] + summary["year_mismatch"] + summary["handle_resolved_title_unverified"] > 0
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
