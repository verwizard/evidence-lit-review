"""Shared stdlib scholarly HTTP & dual-window query primitives (arXiv, OpenReview, OpenAlex, Crossref)."""

from __future__ import annotations

import html
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .atomic_io import install_loopback_no_proxy
    from .bus_schema import extract_arxiv_and_openreview, fold_doi
except ImportError:  # pragma: no cover
    from atomic_io import install_loopback_no_proxy  # type: ignore
    from bus_schema import extract_arxiv_and_openreview, fold_doi  # type: ignore

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ARXIV_MIN_INTERVAL_SEC = 3.0
_ARXIV_RATE_LOCK = threading.Lock()
_LAST_ARXIV_TS = 0.0
OPENREVIEW_API2_SEARCH_URL = "https://api2.openreview.net/notes/search"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}

STOPWORDS = {
    "the", "and", "for", "with", "from", "using", "via", "into", "over", "under", "across",
    "towards", "toward", "based", "study", "analysis", "method", "methods", "approach", "model", "models",
}


def build_default_headers(mailto: str | None = None) -> dict[str, str]:
    contact = f" (mailto:{mailto})" if mailto else ""
    return {
        "User-Agent": f"evidence-research-skills/4.0.0{contact}",
        "Accept": "application/json, application/atom+xml, text/xml, */*",
    }


def normalize_scholarly_text(text: str) -> str:
    """Fold accents while preserving Latin alphanumeric and CJK characters."""
    decomposed = unicodedata.normalize("NFKD", html.unescape(text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = stripped.lower()
    cleaned = re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


SHORT_TECH_TOKENS = {"bn", "gn", "ln", "dg", "da", "rl", "qa", "cv", "kl", "em", "f1", "lr", "2d", "3d", "4d", "6d"}


def _light_stem(tok: str) -> str:
    for suf in ("ation", "tion", "ing", "ed", "es", "s"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 4:
            return tok[: -len(suf)]
    return tok


def tokenize_concepts(text: str) -> set[str]:
    norm = normalize_scholarly_text(text)
    tokens: set[str] = set()
    for tok in norm.split():
        if re.search(r"[\u4e00-\u9fff]", tok):
            if len(tok) >= 2:
                tokens.add(tok)
                for idx in range(len(tok) - 1):
                    tokens.add(tok[idx : idx + 2])
        elif (len(tok) >= 3 or tok in SHORT_TECH_TOKENS) and tok not in STOPWORDS:
            tokens.add(_light_stem(tok))
    return tokens


def token_overlap_ratio(query_text: str, candidate_text: str) -> float:
    q_toks = tokenize_concepts(query_text)
    if not q_toks:
        return 0.0
    c_toks = tokenize_concepts(candidate_text)
    if not c_toks:
        return 0.0
    return len(q_toks & c_toks) / float(len(q_toks))


def http_get_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    max_retries: int = 2,
) -> tuple[int, str | None, str | None]:
    install_loopback_no_proxy()
    hdrs = headers or build_default_headers()
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=hdrs, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
                return status, raw.decode("utf-8", errors="replace"), None
        except urllib.error.HTTPError as exc:
            status = exc.code
            last_err = f"HTTP {status}: {exc.reason}"
            if status in {429, 500, 502, 503, 504} and attempt < max_retries:
                time.sleep(0.6 * (2**attempt))
                continue
            return status, None, last_err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(0.5 * (2**attempt))
                continue
            return 0, None, last_err
    return 0, None, last_err


def _reconstruct_openalex_abstract(inv: dict | None) -> str:
    if not isinstance(inv, dict) or not inv:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    pos_to_word[pos] = str(word)
    if not pos_to_word:
        return ""
    return " ".join(pos_to_word[idx] for idx in sorted(pos_to_word))[:1600]


def search_arxiv_window(
    query: str,
    *,
    start_date: date,
    end_date: date,
    max_results: int = 8,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[list[dict[str, object]], str | None]:
    global _LAST_ARXIV_TS
    terms = [tok for tok in re.findall(r'[A-Za-z0-9\-]+|"[^"]+"', query) if tok.lower() not in STOPWORDS]
    if not terms:
        terms = [query.strip()]
    q_expr = " AND ".join(f"all:{t}" for t in terms[:4])
    start_stamp = start_date.strftime("%Y%m%d") + "0000"
    end_stamp = end_date.strftime("%Y%m%d") + "2359"
    full_search = f"({q_expr}) AND submittedDate:[{start_stamp} TO {end_stamp}]"
    params = {
        "search_query": full_search,
        "start": "0",
        "max_results": str(max(1, min(25, max_results))),
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    url = f"{ARXIV_API_URL}?{urllib.parse.urlencode(params)}"
    if ARXIV_MIN_INTERVAL_SEC > 0:
        with _ARXIV_RATE_LOCK:
            now = time.monotonic()
            if _LAST_ARXIV_TS > 0.0:
                wait_s = ARXIV_MIN_INTERVAL_SEC - (now - _LAST_ARXIV_TS)
                if wait_s > 0:
                    time.sleep(wait_s)
            _LAST_ARXIV_TS = time.monotonic()
    status, body, err = http_get_text(url, headers=headers, timeout=timeout, max_retries=1)
    if err or not body or status != 200:
        return [], err or f"HTTP {status}"
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        return [], f"arxiv_xml_error: {exc}"

    results: list[dict[str, object]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        id_el = entry.find("atom:id", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        sum_el = entry.find("atom:summary", ATOM_NS)
        pub_el = entry.find("atom:published", ATOM_NS)
        raw_id = (id_el.text or "").strip() if id_el is not None else ""
        title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
        if not title or title.lower() == "error":
            continue
        summary = re.sub(r"\s+", " ", (sum_el.text or "")).strip() if sum_el is not None else ""
        pub_date = ((pub_el.text or "").strip()[:10]) if pub_el is not None else ""
        arxiv_id, _ = extract_arxiv_and_openreview("", raw_id)
        authors = [
            (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
            for a in entry.findall("atom:author", ATOM_NS)
        ]
        results.append(
            {
                "title": title,
                "authors": "; ".join(a for a in authors if a),
                "year": pub_date[:4] if len(pub_date) >= 4 else "",
                "published_date": pub_date,
                "venue": "arXiv",
                "doi": f"10.48550/arXiv.{arxiv_id}" if arxiv_id else "",
                "arxiv_id": arxiv_id,
                "openreview_id": "",
                "source_url": raw_id or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else ""),
                "abstract": summary[:1600],
                "origin_source": "arXiv",
            }
        )
    return results[:max_results], None


def search_openreview_notes(
    query: str,
    *,
    start_date: date,
    end_date: date,
    max_results: int = 8,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[list[dict[str, object]], str | None]:
    params = {
        "term": query,
        "limit": str(max(1, min(20, max_results * 2))),
    }
    url = f"{OPENREVIEW_API2_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout, max_retries=1)
    if err or not body or status != 200:
        return [], err or f"HTTP {status}"
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return [], f"openreview_json_error: {exc}"

    start_ms = int(datetime(start_date.year, start_date.month, start_date.day).timestamp() * 1000)
    end_ms = int(datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59).timestamp() * 1000)
    results: list[dict[str, object]] = []

    def _unwrap(val: object) -> str:
        if isinstance(val, dict) and "value" in val:
            v = val["value"]
            if isinstance(v, list):
                return "; ".join(str(x) for x in v)
            return str(v or "")
        if isinstance(val, list):
            return "; ".join(str(x) for x in val)
        return str(val or "")

    for note in payload.get("notes") or []:
        if not isinstance(note, dict):
            continue
        cdate = note.get("cdate") or note.get("tcdate") or 0
        if isinstance(cdate, (int, float)) and cdate > 0:
            if cdate < start_ms or cdate > end_ms:
                continue
            pub_dt = datetime.utcfromtimestamp(cdate / 1000.0).strftime("%Y-%m-%d")
        else:
            pub_dt = ""
        content = note.get("content") or {}
        if not isinstance(content, dict):
            continue
        title = re.sub(r"\s+", " ", _unwrap(content.get("title"))).strip()
        if not title:
            continue
        abstract = re.sub(r"\s+", " ", _unwrap(content.get("abstract"))).strip()
        authors = _unwrap(content.get("authors"))
        venue = _unwrap(content.get("venue")) or "OpenReview"
        forum_id = str(note.get("forum") or note.get("id") or "").strip()
        results.append(
            {
                "title": title,
                "authors": authors,
                "year": pub_dt[:4] if len(pub_dt) >= 4 else "",
                "published_date": pub_dt,
                "venue": venue,
                "doi": "",
                "arxiv_id": "",
                "openreview_id": forum_id,
                "source_url": f"https://openreview.net/forum?id={forum_id}" if forum_id else "",
                "abstract": abstract[:1600],
                "origin_source": "OpenReview",
            }
        )
        if len(results) >= max_results:
            break
    return results, None


def search_openalex_window(
    query: str,
    *,
    start_date: date,
    end_date: date,
    max_results: int = 8,
    mailto: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[list[dict[str, object]], str | None]:
    params: dict[str, str] = {
        "search": query,
        "filter": f"from_publication_date:{start_date.isoformat()},to_publication_date:{end_date.isoformat()}",
        "per-page": str(max(1, min(25, max_results))),
    }
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key
    if mailto:
        params["mailto"] = mailto
    url = f"{OPENALEX_WORKS_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], err or f"HTTP {status}"
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return [], f"openalex_json_error: {exc}"

    results: list[dict[str, object]] = []
    for work in payload.get("results") or []:
        if not isinstance(work, dict) or work.get("is_retracted"):
            continue
        title = re.sub(r"\s+", " ", html.unescape(str(work.get("title") or ""))).strip()
        if not title:
            continue
        raw_doi = fold_doi(str(work.get("doi") or ""))
        pri = work.get("primary_location") or {}
        src = (pri.get("source") or {}) if isinstance(pri, dict) else {}
        venue = str(src.get("display_name") or "").strip()
        landing = str(pri.get("landing_page_url") or "") if isinstance(pri, dict) else ""
        arxiv_id, openreview_id = extract_arxiv_and_openreview(raw_doi, landing)
        authors = [
            str(((a or {}).get("author") or {}).get("display_name") or "").strip()
            for a in (work.get("authorships") or [])[:8]
        ]
        pub_date = str(work.get("publication_date") or "")
        pub_year = str(work.get("publication_year") or (pub_date[:4] if len(pub_date) >= 4 else ""))
        results.append(
            {
                "title": title,
                "authors": "; ".join(a for a in authors if a),
                "year": pub_year,
                "published_date": pub_date,
                "venue": venue or ("arXiv" if arxiv_id else ""),
                "doi": raw_doi,
                "arxiv_id": arxiv_id,
                "openreview_id": openreview_id,
                "source_url": (f"https://doi.org/{raw_doi}" if raw_doi else landing) or str(work.get("id") or ""),
                "abstract": _reconstruct_openalex_abstract(work.get("abstract_inverted_index")),
                "cited_by_count": work.get("cited_by_count"),
                "origin_source": "OpenAlex",
            }
        )
    return results[:max_results], None


def search_crossref_window(
    query: str,
    *,
    start_date: date,
    end_date: date,
    max_results: int = 8,
    mailto: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[list[dict[str, object]], str | None]:
    params: dict[str, str] = {
        "query.bibliographic": query,
        "filter": f"from-pub-date:{start_date.isoformat()},until-pub-date:{end_date.isoformat()}",
        "rows": str(max(1, min(20, max_results))),
    }
    if mailto:
        params["mailto"] = mailto
    url = f"{CROSSREF_WORKS_URL}?{urllib.parse.urlencode(params)}"
    status, body, err = http_get_text(url, headers=headers, timeout=timeout)
    if err or not body or status != 200:
        return [], err or f"HTTP {status}"
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return [], f"crossref_json_error: {exc}"

    results: list[dict[str, object]] = []
    for item in ((payload.get("message") or {}).get("items") or []):
        if not isinstance(item, dict):
            continue
        titles = item.get("title") or []
        title = re.sub(r"\s+", " ", html.unescape(str(titles[0] if titles else ""))).strip()
        if not title:
            continue
        doi = fold_doi(str(item.get("DOI") or ""))
        containers = item.get("container-title") or []
        venue = re.sub(r"\s+", " ", html.unescape(str(containers[0] if containers else ""))).strip()
        raw_abs = re.sub(r"<[^>]+>", " ", html.unescape(str(item.get("abstract") or "")))
        abstract = re.sub(r"\s+", " ", raw_abs).strip()[:1600]
        dp = (
            (item.get("published") or {}).get("date-parts")
            or (item.get("issued") or {}).get("date-parts")
            or [[None]]
        )
        yr = str(dp[0][0]) if (dp and dp[0] and dp[0][0]) else ""
        authors_list: list[str] = []
        for auth in (item.get("author") or [])[:8]:
            if isinstance(auth, dict):
                nm = f"{auth.get('given', '')} {auth.get('family', '')}".strip() or str(auth.get("name") or "").strip()
                if nm:
                    authors_list.append(nm)
        results.append(
            {
                "title": title,
                "authors": "; ".join(authors_list),
                "year": yr,
                "published_date": yr,
                "venue": venue,
                "doi": doi,
                "arxiv_id": "",
                "openreview_id": "",
                "source_url": f"https://doi.org/{doi}" if doi else str(item.get("URL") or ""),
                "abstract": abstract,
                "cited_by_count": item.get("is-referenced-by-count"),
                "origin_source": "Crossref",
            }
        )
    return results[:max_results], None
