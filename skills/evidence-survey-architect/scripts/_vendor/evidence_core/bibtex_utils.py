"""Shared 100% stdlib BibTeX entry construction, subsetting, and balanced-brace parsing."""

from __future__ import annotations

import re

BIB_ENTRY_START_RE = re.compile(r"@([A-Za-z]+)\s*([\{\(])")


def _cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def normalize_doi_plain(doi: str) -> str:
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE)


def split_bib_authors(authors_raw: str) -> list[str]:
    if not authors_raw:
        return []
    if ";" in authors_raw or "；" in authors_raw:
        return [a.strip() for a in re.split(r"[;；]+", authors_raw) if a.strip()]
    return [a.strip() for a in re.split(r"\s+and\s+", authors_raw) if a.strip()]


def make_cite_key(row: dict[str, str], used_keys: set[str]) -> str:
    raw = re.sub(r"[^A-Za-z0-9_:\-]", "", _cell(row, "cite_key"))
    if not raw:
        authors = split_bib_authors(_cell(row, "authors"))
        first_token = "ref"
        if authors:
            first_author = authors[0]
            surname = first_author.split(",", 1)[0] if "," in first_author else first_author.split()[-1]
            cleaned = re.sub(r"[^A-Za-z0-9]", "", surname).lower()
            if cleaned:
                first_token = cleaned
        year = _cell(row, "year") or "nd"
        rec_id = re.sub(r"[^A-Za-z0-9]", "", _cell(row, "record_id")).lower()
        raw = f"{first_token}{year}_{rec_id}" if rec_id else f"{first_token}{year}"
    candidate = raw
    suffix = 2
    while candidate in used_keys:
        candidate = f"{raw}_{suffix}"
        suffix += 1
    used_keys.add(candidate)
    return candidate


def infer_bib_entry_types(doc_type: str, venue_type: str) -> tuple[str, str, str]:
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


def _escape_bib_text(value: str) -> str:
    """Escape raw LaTeX special characters (&, %, _) safely for BibTeX values."""
    s = value or ""
    s = re.sub(r"(?<!\\)&", r"\&", s)
    s = re.sub(r"(?<!\\)%", r"\%", s)
    return s


def build_bibtex_entry_map(
    reference_map: list[dict[str, str]],
    screening: list[dict[str, str]],
    bibliometrics: list[dict[str, str]],
    *,
    escape_tex_specials: bool = False,
) -> tuple[dict[str, str], list[dict[str, object]], dict[str, dict[str, str]]]:
    """Build (cite_key -> BibTeX block, CSL-JSON items, cite_key -> reference_map row)."""
    sc_by_id = {_cell(r, "record_id"): r for r in screening if _cell(r, "record_id")}
    bib_by_id = {_cell(r, "record_id"): r for r in bibliometrics if _cell(r, "record_id")}
    used_keys: set[str] = set()
    entries_by_key: dict[str, str] = {}
    row_by_key: dict[str, dict[str, str]] = {}
    csl_items: list[dict[str, object]] = []

    for row in reference_map:
        rec_id = _cell(row, "record_id")
        sc = sc_by_id.get(rec_id, {})
        bm = bib_by_id.get(rec_id, {})
        cite_key = make_cite_key(row, used_keys)
        bib_type, venue_field, csl_type = infer_bib_entry_types(_cell(sc, "document_type"), _cell(bm, "venue_type"))

        authors_list = split_bib_authors(_cell(row, "authors"))
        title = _cell(row, "title") or "Untitled"
        year = _cell(row, "year")
        venue = _cell(row, "venue")
        doi = normalize_doi_plain(_cell(row, "doi"))
        arxiv_id = _cell(row, "arxiv_id")
        openreview_id = _cell(row, "openreview_id")
        url = _cell(row, "source_url")
        if not url and openreview_id:
            url = f"https://openreview.net/forum?id={openreview_id}"
        elif not url and arxiv_id:
            url = f"https://arxiv.org/abs/{arxiv_id}"
        strength = _cell(row, "evidence_strength")

        title_bib = _escape_bib_text(title) if escape_tex_specials else title
        venue_bib = _escape_bib_text(venue) if escape_tex_specials else venue

        fields: list[tuple[str, str]] = []
        if authors_list:
            fields.append(("author", " and ".join(authors_list)))
        fields.append(("title", f"{{{title_bib}}}"))
        if venue_bib:
            fields.append((venue_field, venue_bib))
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
        entries_by_key[cite_key] = f"@{bib_type}{{{cite_key},\n" + ",\n".join(body_lines) + "\n}"
        row_by_key[cite_key] = row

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

    return entries_by_key, csl_items, row_by_key


def build_bibtex_and_csl(
    reference_map: list[dict[str, str]],
    screening: list[dict[str, str]],
    bibliometrics: list[dict[str, str]],
) -> tuple[str, list[dict[str, object]]]:
    entries_by_key, csl_items, _ = build_bibtex_entry_map(reference_map, screening, bibliometrics)
    bib_text = ("\n\n".join(entries_by_key.values()) + "\n") if entries_by_key else ""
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
