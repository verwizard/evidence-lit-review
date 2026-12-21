#!/usr/bin/env python3
"""Stdlib-first open full-text fetcher and structured section/table extractor for evidence-lit-review."""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path

try:
    from schema import CSV_SCHEMAS, extract_arxiv_and_openreview, record_verification_tool
except ImportError:  # pragma: no cover
    from .schema import CSV_SCHEMAS, extract_arxiv_and_openreview, record_verification_tool

ARXIV_HTML_BASE = "https://arxiv.org/html/"
ARXIV_PDF_BASE = "https://arxiv.org/pdf/"
ARXIV_API_URL = "https://export.arxiv.org/api/query"
CROSSREF_WORKS_URL = "https://api.crossref.org/works/"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
XML_TAG_RE = re.compile(r"<[^>]+>")

ACL_PAGE_RE = re.compile(r"https?://aclanthology\.org/([A-Za-z0-9.\-_]+)/?$", re.IGNORECASE)
PDF_HEADING_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+){0,2}|[A-Z](?:\.\d+){1,2}|Appendix\s+[A-Z])\.?\s+[A-Z][^\n]{2,100}"
    r"|(?:Abstract|Introduction|Related\s+Work|Background|Method(?:ology|s)?|Experiments?|"
    r"Results?|Discussion|Limitations?|Conclusion(?:s)?|References|Appendix))$",
    re.IGNORECASE,
)
TABLE_MENTION_RE = re.compile(r"\bTable\s+(\d+|[A-Z]\.?\d+)\b", re.IGNORECASE)
FIG_MENTION_RE = re.compile(r"\b(?:Fig\.?|Figure)\s+(\d+|[A-Z]\.?\d+)\b", re.IGNORECASE)


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def base_arxiv_id(arxiv_id: str) -> str:
    cleaned = re.sub(r"^arxiv:", "", (arxiv_id or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"v\d+$", "", cleaned, flags=re.IGNORECASE)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", " ", (text or "").lower())).strip()


def clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def build_headers(mailto: str | None = None) -> dict[str, str]:
    contact = f" (mailto:{mailto})" if mailto else ""
    return {
        "User-Agent": f"evidence-lit-review-fulltext/3.1.1{contact}",
        "Accept": "text/html, application/pdf, application/atom+xml;q=0.9, */*;q=0.8",
    }


def http_get_bytes(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 25.0,
    max_retries: int = 2,
    backoff_base: float = 0.8,
) -> tuple[int | None, bytes | None, str | None, str | None]:
    """Return (status_code, body_bytes, content_type, error_message)."""
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                ctype = (resp.headers.get("Content-Type") or "").lower()
                return getattr(resp, "status", 200), data, ctype, None
        except urllib.error.HTTPError as exc:
            status = exc.code
            if status in {404, 410}:
                return status, None, None, "not_found"
            last_err = f"HTTP {status}: {exc.reason}"
            if status in {429, 500, 502, 503, 504} and attempt < max_retries:
                time.sleep(backoff_base * (2**attempt))
                continue
            return status, None, None, last_err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(backoff_base * (2**attempt))
                continue
            return None, None, None, last_err
    return None, None, None, last_err


class ArXivHTMLStructuredParser(HTMLParser):
    """Stdlib HTMLParser tailored to LaTeXML / arXiv HTML papers."""

    SKIP_TAGS = {"script", "style", "nav", "header", "footer", "dialog", "aside", "button", "annotation", "annotation-xml"}
    HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.title = ""
        self.abstract_parts: list[str] = []
        self.sections: list[dict[str, object]] = []
        self.tables: list[dict[str, object]] = []
        self.figures: list[str] = []

        self._in_title_tag = False
        self._in_abstract = False
        self._abstract_depth = 0

        self._heading_tag: str | None = None
        self._heading_buf: list[str] = []

        self._in_para = False
        self._para_buf: list[str] = []

        self._figure_stack: list[dict[str, object]] = []
        self._in_figcaption = False
        self._figcaption_buf: list[str] = []
        self._current_table_caption = ""

        self._table_depth = 0
        self._current_rows: list[list[str]] = []
        self._in_tr = False
        self._current_row: list[str] = []
        self._in_cell = False
        self._cell_buf: list[str] = []

    def _current_section(self) -> dict[str, object]:
        if not self.sections:
            self.sections.append({"level": 1, "heading": "Document Body", "paragraphs": []})
        return self.sections[-1]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls = attr_map.get("class", "").lower()

        if t in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return

        if t == "title":
            self._in_title_tag = True
            return

        if "ltx_abstract" in cls:
            self._in_abstract = True
            self._abstract_depth = 1
        elif self._in_abstract:
            self._abstract_depth += 1

        if t == "figure":
            if "ltx_table" in cls:
                fig_kind = "table"
            elif "ltx_figure" in cls:
                fig_kind = "figure"
            else:
                fig_kind = "other"
            self._figure_stack.append(
                {
                    "kind": fig_kind,
                    "table_start_idx": len(self.tables),
                    "captions": [],
                }
            )
        elif t == "figcaption":
            self._in_figcaption = True
            self._figcaption_buf = []
        elif t == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._current_rows = []
                self._current_table_caption = ""
        elif t == "caption" and self._table_depth == 1:
            self._in_figcaption = True
            self._figcaption_buf = []
        elif t == "tr" and self._table_depth == 1:
            self._in_tr = True
            self._current_row = []
        elif t in {"td", "th"} and self._table_depth == 1 and self._in_tr:
            self._in_cell = True
            self._cell_buf = []
        elif t in self.HEADING_TAGS and self._table_depth == 0:
            self._heading_tag = t
            self._heading_buf = []
        elif t in {"p", "li"} and self._table_depth == 0 and not self._in_figcaption and self._heading_tag is None:
            self._in_para = True
            self._para_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return

        if t == "title":
            self._in_title_tag = False
            return

        if self._in_abstract:
            self._abstract_depth -= 1
            if self._abstract_depth <= 0:
                self._in_abstract = False

        if t in {"td", "th"} and self._in_cell:
            self._current_row.append(clean_ws("".join(self._cell_buf)))
            self._in_cell = False
            self._cell_buf = []
        elif t == "tr" and self._in_tr:
            if any(c for c in self._current_row):
                self._current_rows.append(self._current_row)
            self._in_tr = False
            self._current_row = []
        elif t == "table" and self._table_depth > 0:
            if self._table_depth == 1 and self._current_rows:
                # Ignore tiny 1x1 layout tables used by LaTeXML for equations
                max_cols = max(len(r) for r in self._current_rows)
                if len(self._current_rows) >= 2 and max_cols >= 2:
                    self.tables.append(
                        {
                            "caption": self._current_table_caption,
                            "rows": self._current_rows,
                        }
                    )
                self._current_rows = []
                self._current_table_caption = ""
            self._table_depth -= 1
        elif t in {"figcaption", "caption"} and self._in_figcaption:
            cap_text = clean_ws("".join(self._figcaption_buf))
            self._in_figcaption = False
            self._figcaption_buf = []
            if cap_text:
                if t == "caption" and self._table_depth >= 1:
                    self._current_table_caption = cap_text
                elif self._figure_stack:
                    frame = self._figure_stack[-1]
                    if frame["kind"] == "table":
                        frame["captions"].append(cap_text)
                    elif frame["kind"] == "figure":
                        self.figures.append(cap_text)
        elif t == "figure" and self._figure_stack:
            frame = self._figure_stack.pop()
            if frame["kind"] == "table" and frame["captions"]:
                combined_cap = " ".join(str(c) for c in frame["captions"])
                start_idx = int(frame["table_start_idx"])
                for tbl in self.tables[start_idx:]:
                    if not tbl.get("caption"):
                        tbl["caption"] = combined_cap
        elif t == self._heading_tag:
            heading_text = clean_ws("".join(self._heading_buf))
            level = int(t[1])
            self._heading_tag = None
            self._heading_buf = []
            if heading_text:
                if level == 1:
                    self.title = heading_text
                elif heading_text.lower() not in {"abstract", "report github issue"}:
                    self.sections.append({"level": level, "heading": heading_text, "paragraphs": []})
        elif t in {"p", "li"} and self._in_para:
            para_text = clean_ws("".join(self._para_buf))
            self._in_para = False
            self._para_buf = []
            if para_text:
                if self._in_abstract:
                    self.abstract_parts.append(para_text)
                else:
                    sec = self._current_section()
                    sec["paragraphs"].append(para_text)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0 or not data:
            return
        if self._in_title_tag and not self.title:
            cleaned = clean_ws(data)
            if cleaned:
                self.title = cleaned
        if self._in_cell:
            self._cell_buf.append(data)
        elif self._in_figcaption:
            self._figcaption_buf.append(data)
        elif self._heading_tag is not None:
            self._heading_buf.append(data)
        elif self._in_para:
            self._para_buf.append(data)


def render_markdown_table(rows: list[list[str]], max_rows: int = 35) -> str:
    if not rows:
        return ""
    num_cols = max(len(r) for r in rows)
    norm_rows = [
        [c.replace("|", "\\|").replace("\n", " ") for c in (r + [""] * (num_cols - len(r)))]
        for r in rows[:max_rows]
    ]
    header = "| " + " | ".join(norm_rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * num_cols) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm_rows[1:]]
    if len(rows) > max_rows:
        body.append(f"| *... ({len(rows) - max_rows} additional rows truncated)*" + " |" * num_cols)
    return "\n".join([header, sep, *body])


def parse_arxiv_html(html_text: str) -> dict[str, object]:
    parser = ArXivHTMLStructuredParser()
    parser.feed(html_text)
    parser.close()
    # Drop trailing References / Bibliography prose to save context budget
    filtered_sections: list[dict[str, object]] = []
    for sec in parser.sections:
        h_low = str(sec["heading"]).lower().strip()
        if h_low in {"references", "bibliography", "acknowledgments", "acknowledgements"}:
            continue
        filtered_sections.append(sec)
    return {
        "title": parser.title,
        "abstract": " ".join(parser.abstract_parts).strip(),
        "sections": filtered_sections,
        "tables": parser.tables,
        "figures": parser.figures,
    }


def detect_pdf_engine() -> str | None:
    for mod in ("fitz", "pypdf", "PyPDF2", "pdfplumber"):
        try:
            __import__(mod)
            return mod
        except ImportError:
            continue
    return None


def extract_pdf_pages(pdf_bytes: bytes) -> tuple[str | None, list[str]]:
    """Extract per-page text using whichever optional PDF library is installed locally."""
    try:
        import fitz  # type: ignore

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            return "pymupdf", [page.get_text("text") or "" for page in doc]
        finally:
            doc.close()
    except ImportError:
        pass

    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(io.BytesIO(pdf_bytes))
            return mod_name, [(page.extract_text() or "") for page in reader.pages]
        except ImportError:
            continue

    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            return "pdfplumber", [(page.extract_text() or "") for page in pdf.pages]
    except ImportError:
        pass

    return None, []


def structure_pdf_pages(pages: list[str]) -> dict[str, object]:
    headings: list[str] = []
    table_anchors: list[str] = []
    figure_anchors: list[str] = []
    seen_tables: set[str] = set()
    seen_figs: set[str] = set()
    sections: list[dict[str, object]] = []

    for page_idx, raw_text in enumerate(pages, start=1):
        lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
        for ln in lines:
            if len(ln) <= 105 and PDF_HEADING_RE.match(ln):
                headings.append(f"p. {page_idx}: {ln}")
            for tm in TABLE_MENTION_RE.finditer(ln):
                key = tm.group(1).upper()
                if key not in seen_tables and len(ln) <= 180:
                    seen_tables.add(key)
                    table_anchors.append(f"Table {tm.group(1)} (p. {page_idx}): {ln}")
            for fm in FIG_MENTION_RE.finditer(ln):
                key = fm.group(1).upper()
                if key not in seen_figs and len(ln) <= 180:
                    seen_figs.add(key)
                    figure_anchors.append(f"Fig. {fm.group(1)} (p. {page_idx}): {ln}")
        cleaned_page = re.sub(r"\s+", " ", raw_text or "").strip()
        if cleaned_page:
            sections.append({"level": 2, "heading": f"Page {page_idx}", "paragraphs": [cleaned_page]})

    return {
        "title": "",
        "abstract": "",
        "headings_index": headings,
        "table_anchors": table_anchors,
        "figures": figure_anchors,
        "sections": sections,
        "tables": [],
        "page_count": len(pages),
    }


def fetch_arxiv_abstract_fallback(
    arxiv_id: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> tuple[dict[str, object] | None, str | None]:
    url = f"{ARXIV_API_URL}?id_list={urllib.parse.quote(arxiv_id)}"
    st, raw_bytes, _, err = http_get_bytes(url, headers=headers, timeout=timeout)
    if err or not raw_bytes or st != 200:
        return None, err or f"HTTP {st}"
    try:
        root = ET.fromstring(raw_bytes.decode("utf-8", errors="replace"))
    except ET.ParseError as exc:
        return None, f"xml_error: {exc}"
    entry = root.find("atom:entry", ATOM_NS)
    if entry is None:
        return None, "not_found"
    title_el = entry.find("atom:title", ATOM_NS)
    summary_el = entry.find("atom:summary", ATOM_NS)
    comment_el = entry.find("arxiv:comment", ATOM_NS)
    jref_el = entry.find("arxiv:journal_ref", ATOM_NS)
    return {
        "title": clean_ws(title_el.text or "") if title_el is not None else "",
        "abstract": clean_ws(summary_el.text or "") if summary_el is not None else "",
        "comment": clean_ws(comment_el.text or "") if comment_el is not None else "",
        "journal_ref": clean_ws(jref_el.text or "") if jref_el is not None else "",
        "sections": [],
        "tables": [],
        "figures": [],
    }, None


def find_local_pdf(local_pdf_dir: Path | None, row: dict[str, str]) -> Path | None:
    if not local_pdf_dir or not local_pdf_dir.is_dir():
        return None
    rid = cell(row, "record_id")
    ax = base_arxiv_id(cell(row, "arxiv_id"))
    for stem in (rid, ax):
        if stem:
            cand = local_pdf_dir / f"{stem}.pdf"
            if cand.is_file():
                return cand
    norm_t = normalize_text(cell(row, "title"))
    if not norm_t:
        return None
    best_path: Path | None = None
    best_sim = 0.0
    for pdf_path in sorted(local_pdf_dir.glob("*.pdf")):
        sim = SequenceMatcher(None, norm_t, normalize_text(pdf_path.stem)).ratio()
        if sim > best_sim:
            best_sim = sim
            best_path = pdf_path
    return best_path if best_sim >= 0.80 else None


def derive_remote_pdf_urls(row: dict[str, str]) -> list[str]:
    urls: list[str] = []
    src_url = cell(row, "source_url")
    arxiv_id = base_arxiv_id(cell(row, "arxiv_id"))
    or_id = cell(row, "openreview_id")
    if src_url.lower().endswith(".pdf"):
        urls.append(src_url)
    elif src_url:
        acl_m = ACL_PAGE_RE.match(src_url)
        if acl_m:
            urls.append(f"https://aclanthology.org/{acl_m.group(1)}.pdf")
        elif "openreview.net/forum?id=" in src_url.lower():
            urls.append(re.sub(r"/forum\?id=", "/pdf?id=", src_url, flags=re.IGNORECASE))
    if or_id:
        or_pdf = f"https://openreview.net/pdf?id={or_id}"
        if or_pdf not in urls:
            urls.append(or_pdf)
    if arxiv_id:
        ax_pdf = f"{ARXIV_PDF_BASE}{arxiv_id}.pdf"
        if ax_pdf not in urls:
            urls.append(ax_pdf)
    return urls


def render_evidence_card(
    row: dict[str, str],
    parsed: dict[str, object],
    *,
    source_mode: str,
    source_used: str,
    max_chars_per_section: int,
    tables_only: bool,
    section_filter: re.Pattern[str] | None,
    note: str = "",
) -> str:
    rid = cell(row, "record_id")
    lines = [
        f"# {rid}: {cell(row, 'title') or parsed.get('title', '')}",
        "",
        f"- **authors**: {cell(row, 'authors')}",
        f"- **year**: {cell(row, 'year')} | **venue**: {cell(row, 'venue')} | **doi**: {cell(row, 'doi') or 'none'} | **arxiv_id**: {cell(row, 'arxiv_id') or 'none'}",
        f"- **source_mode**: `{source_mode}` | **source_used**: {source_used}",
        f"- **fetched_date**: {date.today().isoformat()}",
    ]
    if note:
        lines.append(f"- **note**: {note}")
    if parsed.get("comment"):
        lines.append(f"- **arxiv_comment**: {parsed['comment']}")
    if parsed.get("journal_ref"):
        lines.append(f"- **arxiv_journal_ref**: {parsed['journal_ref']}")
    lines.append("")

    abstract = str(parsed.get("abstract") or "").strip()
    if abstract:
        lines.extend(["## Abstract", "", abstract, ""])

    headings_index = parsed.get("headings_index") or []
    sections = parsed.get("sections") or []
    if headings_index:
        lines.append("## Detected Section Headings (PDF)")
        lines.append("")
        for h in headings_index[:40]:
            lines.append(f"- {h}")
        lines.append("")
    elif sections:
        lines.append("## Section Outline")
        lines.append("")
        for sec in sections:
            indent = "  " * max(0, int(sec.get("level", 2)) - 2)
            lines.append(f"{indent}- {sec['heading']}")
        lines.append("")

    table_anchors = parsed.get("table_anchors") or []
    if table_anchors:
        lines.append("## Table Anchors (PDF)")
        lines.append("")
        for ta in table_anchors[:30]:
            lines.append(f"- {ta}")
        lines.append("")

    figures = parsed.get("figures") or []
    if figures:
        lines.append("## Figure Captions / Anchors")
        lines.append("")
        for idx, fig in enumerate(figures[:25], start=1):
            lines.append(f"- **Fig. {idx}**: {fig}")
        lines.append("")

    tables = parsed.get("tables") or []
    if tables:
        lines.append(f"## Extracted Tables ({len(tables)})")
        lines.append("")
        for idx, tbl in enumerate(tables, start=1):
            cap = str(tbl.get("caption") or f"Table {idx}")
            lines.append(f"### Table {idx}: {cap}")
            lines.append("")
            lines.append(render_markdown_table(tbl.get("rows") or []))
            lines.append("")

    if not tables_only and sections:
        lines.append("## Section Excerpts")
        lines.append("")
        for sec in sections:
            heading = str(sec.get("heading") or "")
            if section_filter and not section_filter.search(heading):
                continue
            body = "\n\n".join(str(p) for p in (sec.get("paragraphs") or []))
            if not body:
                continue
            if len(body) > max_chars_per_section:
                body = body[:max_chars_per_section].rstrip() + " ... [truncated]"
            lines.append(f"### {heading}")
            lines.append("")
            lines.append(body)
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def normalize_doi(doi: str) -> str:
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE).strip()


def reconstruct_openalex_abstract(inv_index: object) -> str:
    if not isinstance(inv_index, dict) or not inv_index:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv_index.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int) and pos >= 0:
                    pos_to_word[pos] = str(word)
    if not pos_to_word:
        return ""
    return clean_ws(" ".join(pos_to_word[idx] for idx in sorted(pos_to_word)))


def fetch_doi_abstract_fallback(
    doi: str,
    *,
    headers: dict[str, str],
    mailto: str | None,
    timeout: float,
) -> tuple[dict[str, object] | None, str | None, str | None]:
    """Fetch official abstract for non-arXiv paywalled DOIs via Crossref -> OpenAlex fallback."""
    clean = normalize_doi(doi)
    if not clean or clean.lower().startswith("10.48550/arxiv."):
        return None, None, "no_publisher_doi"

    # 1. Crossref /works/{doi}
    cr_params = {"mailto": mailto} if mailto else {}
    cr_suffix = f"?{urllib.parse.urlencode(cr_params)}" if cr_params else ""
    cr_url = f"{CROSSREF_WORKS_URL}{urllib.parse.quote(clean, safe='')}{cr_suffix}"
    st, raw_bytes, _, _ = http_get_bytes(cr_url, headers=headers, timeout=timeout)
    if st == 200 and raw_bytes:
        try:
            msg = json.loads(raw_bytes.decode("utf-8", errors="replace")).get("message") or {}
        except json.JSONDecodeError:
            msg = {}
        raw_abs = str(msg.get("abstract") or "").strip()
        if raw_abs:
            abs_text = clean_ws(XML_TAG_RE.sub(" ", raw_abs))
            titles = msg.get("title") or []
            return (
                {
                    "title": clean_ws(str(titles[0] if titles else "")),
                    "abstract": abs_text,
                    "sections": [],
                    "tables": [],
                    "figures": [],
                },
                f"https://doi.org/{clean} (Crossref abstract)",
                None,
            )

    # 2. OpenAlex /works/https://doi.org/{doi} (abstract_inverted_index)
    oa_params: dict[str, str] = {}
    if mailto:
        oa_params["mailto"] = mailto
    oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if oa_key:
        oa_params["api_key"] = oa_key
    oa_suffix = f"?{urllib.parse.urlencode(oa_params)}" if oa_params else ""
    oa_url = f"{OPENALEX_WORKS_URL}/https://doi.org/{urllib.parse.quote(clean, safe='')}{oa_suffix}"
    st, raw_bytes, _, err = http_get_bytes(oa_url, headers=headers, timeout=timeout)
    if st == 200 and raw_bytes:
        try:
            work = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            work = {}
        abs_text = reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
        if abs_text:
            return (
                {
                    "title": clean_ws(str(work.get("display_name") or work.get("title") or "")),
                    "abstract": abs_text,
                    "sections": [],
                    "tables": [],
                    "figures": [],
                },
                f"https://doi.org/{clean} (OpenAlex abstract)",
                None,
            )
    return None, None, err or "no_abstract_in_crossref_or_openalex"


def fetch_record_fulltext(
    row: dict[str, str],
    *,
    local_pdf_dir: Path | None,
    headers: dict[str, str],
    timeout: float,
    mailto: str | None = None,
) -> dict[str, object]:
    """Fetch open full text via local PDF -> arXiv HTML -> remote open PDF -> arXiv abstract fallback."""
    doi = cell(row, "doi")
    url = cell(row, "source_url")
    ax_raw, _ = extract_arxiv_and_openreview(doi, url, cell(row, "arxiv_id"), cell(row, "openreview_id"))
    arxiv_id = base_arxiv_id(ax_raw)

    # 1. Local PDF match
    local_pdf = find_local_pdf(local_pdf_dir, row)
    if local_pdf is not None:
        engine, pages = extract_pdf_pages(local_pdf.read_bytes())
        if engine and pages:
            return {
                "source_mode": "local_pdf",
                "suggested_full_text_status": "full_text",
                "source_used": str(local_pdf),
                "pdf_engine": engine,
                "parsed": structure_pdf_pages(pages),
                "note": f"Parsed {len(pages)} PDF pages locally via {engine}.",
            }
        return {
            "source_mode": "unavailable",
            "suggested_full_text_status": "not_checked",
            "source_used": str(local_pdf),
            "pdf_engine": None,
            "parsed": {"sections": [], "tables": [], "figures": []},
            "note": "Local PDF found, but no optional PDF parser is installed (install `pypdf` or `pymupdf`).",
        }

    # 2. Official arXiv HTML (100% stdlib)
    if arxiv_id:
        html_url = f"{ARXIV_HTML_BASE}{arxiv_id}"
        st, body_bytes, ctype, err = http_get_bytes(html_url, headers=headers, timeout=timeout)
        if st == 200 and body_bytes and (not ctype or "html" in ctype):
            html_text = body_bytes.decode("utf-8", errors="replace")
            parsed = parse_arxiv_html(html_text)
            if parsed.get("sections") or parsed.get("tables") or parsed.get("abstract"):
                return {
                    "source_mode": "arxiv_html",
                    "suggested_full_text_status": "full_text",
                    "source_used": html_url,
                    "pdf_engine": "stdlib_html_parser",
                    "parsed": parsed,
                    "note": "",
                }

    # 3. Remote Open-Access PDF (if optional local PDF engine is available)
    pdf_urls = derive_remote_pdf_urls(row)
    pdf_engine = detect_pdf_engine()
    pdf_hint = ""
    if pdf_urls and pdf_engine:
        for pdf_url in pdf_urls:
            st, body_bytes, ctype, err = http_get_bytes(pdf_url, headers=headers, timeout=timeout)
            if st == 200 and body_bytes and (body_bytes[:4] == b"%PDF" or (ctype and "pdf" in ctype)):
                engine, pages = extract_pdf_pages(body_bytes)
                if engine and pages:
                    return {
                        "source_mode": "remote_pdf",
                        "suggested_full_text_status": "full_text",
                        "source_used": pdf_url,
                        "pdf_engine": engine,
                        "parsed": structure_pdf_pages(pages),
                        "note": f"Parsed {len(pages)} PDF pages via {engine}.",
                    }
    elif pdf_urls and not pdf_engine:
        pdf_hint = (
            f"Open PDF candidate available ({pdf_urls[0]}), but no optional local PDF engine "
            "(pymupdf/pypdf/pdfplumber) is installed; install `pypdf` or `pymupdf` for PDF parsing."
        )

    # 4. arXiv API abstract + venue comment fallback
    if arxiv_id:
        fb_parsed, fb_err = fetch_arxiv_abstract_fallback(arxiv_id, headers=headers, timeout=timeout)
        if fb_parsed:
            return {
                "source_mode": "arxiv_abstract",
                "suggested_full_text_status": "abstract_only",
                "source_used": f"https://arxiv.org/abs/{arxiv_id}",
                "pdf_engine": None,
                "parsed": fb_parsed,
                "note": pdf_hint or "arXiv HTML unavailable; fell back to official arXiv abstract/comment metadata.",
            }
        return {
            "source_mode": "unavailable",
            "suggested_full_text_status": "not_checked",
            "source_used": f"https://arxiv.org/abs/{arxiv_id}",
            "pdf_engine": None,
            "parsed": {"sections": [], "tables": [], "figures": []},
            "note": fb_err or pdf_hint or "Unable to retrieve arXiv HTML or abstract.",
        }

    # 5. Non-arXiv publisher DOI official abstract fallback (Crossref -> OpenAlex)
    clean_doi = normalize_doi(doi)
    if clean_doi and not clean_doi.lower().startswith("10.48550/arxiv."):
        doi_parsed, doi_src, doi_err = fetch_doi_abstract_fallback(
            clean_doi, headers=headers, mailto=mailto, timeout=timeout
        )
        if doi_parsed:
            return {
                "source_mode": "doi_abstract",
                "suggested_full_text_status": "abstract_only",
                "source_used": doi_src or f"https://doi.org/{clean_doi}",
                "pdf_engine": None,
                "parsed": doi_parsed,
                "note": pdf_hint or "Paywalled/non-arXiv publisher DOI; retrieved official abstract metadata only (mark partial unless full PDF verified).",
            }
        if not pdf_hint and doi_err:
            pdf_hint = f"No open full text; Crossref/OpenAlex abstract lookup returned: {doi_err}."

    return {
        "source_mode": "unavailable",
        "suggested_full_text_status": "not_checked",
        "source_used": url or doi or "",
        "pdf_engine": None,
        "parsed": {"sections": [], "tables": [], "figures": []},
        "note": pdf_hint or "No open arXiv HTML or local/open PDF source available.",
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument("--records", default=None, help="Comma-separated record_ids to fetch (e.g. R01,R02)")
    parser.add_argument(
        "--all-candidates",
        action="store_true",
        help="Fetch all screening.csv rows instead of only final_decision='keep' rows",
    )
    parser.add_argument("--local-pdf-dir", default=None, help="Optional folder containing local PDFs")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Cache directory for extracted Markdown cards (default: <project_dir>/_fulltext_cache)",
    )
    parser.add_argument(
        "--max-chars-per-section",
        type=int,
        default=3500,
        help="Max characters emitted per section excerpt (default: 3500)",
    )
    parser.add_argument("--tables-only", action="store_true", help="Emit metadata, outline, and tables without section prose")
    parser.add_argument(
        "--section-filter",
        default=None,
        help="Optional regex matching section headings to include in Section Excerpts",
    )
    parser.add_argument(
        "--update-screening-status",
        action="store_true",
        help="Update screening.csv full_text_status for rows still blank or 'not_checked'",
    )
    parser.add_argument("--mailto", default=None, help="Polite-pool contact email for User-Agent header")
    parser.add_argument("--timeout", type=float, default=25.0, help="Per-request HTTP timeout in seconds")
    parser.add_argument("--force", action="store_true", help="Re-fetch even if <record_id>.md already exists")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    sc_path = project / "screening.csv"
    screening = read_csv_rows(sc_path)
    if not screening:
        raise SystemExit(f"No rows found in {sc_path}")

    requested_ids = {tok.strip() for tok in (args.records or "").split(",") if tok.strip()}
    targets: list[dict[str, str]] = []
    for row in screening:
        rid = cell(row, "record_id")
        if requested_ids:
            if rid in requested_ids:
                targets.append(row)
        elif args.all_candidates or cell(row, "final_decision") == "keep":
            targets.append(row)

    cache_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (project / "_fulltext_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    local_pdf_dir = Path(args.local_pdf_dir).expanduser().resolve() if args.local_pdf_dir else None
    sec_re = re.compile(args.section_filter, re.IGNORECASE) if args.section_filter else None
    headers = build_headers(args.mailto)

    manifest_entries: list[dict[str, object]] = []
    screening_changed = False

    for row in targets:
        rid = cell(row, "record_id") or "unknown"
        card_path = cache_dir / f"{rid}.md"
        if card_path.is_file() and not args.force:
            manifest_entries.append(
                {
                    "record_id": rid,
                    "status": "cached",
                    "card_path": str(card_path),
                }
            )
            continue

        result = fetch_record_fulltext(
            row,
            local_pdf_dir=local_pdf_dir,
            headers=headers,
            timeout=args.timeout,
            mailto=args.mailto,
        )
        parsed = result["parsed"]
        mode = str(result["source_mode"])
        card_text = render_evidence_card(
            row,
            parsed,
            source_mode=mode,
            source_used=str(result["source_used"]),
            max_chars_per_section=args.max_chars_per_section,
            tables_only=args.tables_only,
            section_filter=sec_re,
            note=str(result["note"]),
        )
        card_path.write_text(card_text, encoding="utf-8")

        suggested = str(result["suggested_full_text_status"])
        if args.update_screening_status and suggested in {"full_text", "abstract_only"}:
            cur_status = cell(row, "full_text_status")
            if args.force or cur_status in {"", "not_checked"}:
                row["full_text_status"] = suggested
                screening_changed = True

        manifest_entries.append(
            {
                "record_id": rid,
                "source_mode": mode,
                "suggested_full_text_status": suggested,
                "sections_count": len(parsed.get("sections") or []),
                "tables_count": len(parsed.get("tables") or []),
                "figures_count": len(parsed.get("figures") or []),
                "card_path": str(card_path),
                "note": str(result["note"]),
            }
        )

    if screening_changed:
        write_csv_rows(sc_path, CSV_SCHEMAS["screening.csv"], screening)

    manifest = {
        "project_dir": str(project),
        "cache_dir": str(cache_dir),
        "fetched_as_of": date.today().isoformat(),
        "optional_pdf_engine": detect_pdf_engine(),
        "summary": {
            "targeted": len(targets),
            "full_text": sum(1 for e in manifest_entries if e.get("suggested_full_text_status") == "full_text"),
            "abstract_only": sum(1 for e in manifest_entries if e.get("suggested_full_text_status") == "abstract_only"),
            "cached": sum(1 for e in manifest_entries if e.get("status") == "cached"),
            "unavailable": sum(1 for e in manifest_entries if e.get("source_mode") == "unavailable"),
        },
        "records": manifest_entries,
    }
    (cache_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_verification_tool(project / "metadata.json", "fetch_open_fulltext.py")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
