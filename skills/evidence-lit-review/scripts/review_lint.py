#!/usr/bin/env python3
"""Check structural, relational, semantic, and AI-disclosure consistency in an evidence-lit-review project."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_json, read_text_with_fallback, sha256_file
    from schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        ENUM_SCHEMAS,
        HUMAN_VERIFICATION_STATUSES,
        OPENREVIEW_ID_RE,
        OPTIONAL_FILES,
        REQUIRED_FILES,
        fold_doi,
        record_verification_tool,
    )
except ImportError:  # pragma: no cover - supports python -m scripts.review_lint
    from .atomic_io import atomic_write_json, read_text_with_fallback, sha256_file
    from .schema import (
        ARXIV_ID_RE,
        CSV_SCHEMAS,
        ENUM_SCHEMAS,
        HUMAN_VERIFICATION_STATUSES,
        OPENREVIEW_ID_RE,
        OPTIONAL_FILES,
        REQUIRED_FILES,
        fold_doi,
        record_verification_tool,
    )

FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
# Avoid variable subscripts like x[0] and Markdown links/defs like [1](url) or [1]: url
REF_RE = re.compile(r"(?<![A-Za-z0-9_])\[(\d+)\](?!\s*[\(:])")
RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])\[(\d+)\]\s*[–—-]\s*\[(\d+)\](?!\s*[\(:])"
    r"|(?<![A-Za-z0-9_])\[(\d+)\s*[–—-]\s*(\d+)\](?!\s*[\(:])"
)

DOI_RE = re.compile(
    r"^(?:(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/\S+|cstr:\d{5}\.\d{2}\.[A-Za-z0-9._\-/]+)$",
    re.IGNORECASE,
)
PLACEHOLDER_AUTHOR_RE = re.compile(
    r"authors?\s+listed\s+on|official\s+record|\bsee\s+source\b|\bunknown\s+authors?\b|\btbd\b"
    r"|官网作者|作者列表|待核实|待补充|未知作者|详见原文",
    re.IGNORECASE,
)
GENERIC_LOCATOR_RE = re.compile(
    r"^\s*(?:see\s+(?:evidence_table|table)|same\s+as\s+above|n/?a|tbd)\b",
    re.IGNORECASE,
)
ABSTRACT_LOCATOR_RE = re.compile(
    r"\b(?:abstract|highlights|metadata|title\s+page|landing\s+page)\b"
    r"|摘要|亮点|元数据|首页|题录|着陆页|封面",
    re.IGNORECASE,
)
FULLTEXT_LOCATOR_RE = re.compile(
    r"\bpp?\.?\s*\d|\bpages?\s*\d|\bsec(?:tion)?s?\b|\btables?\b|\bfigs?\b|\bfigures?\b"
    r"|\beq(?:uation)?s?\b|\bappendix\b|\bchap(?:ter)?s?\b|\bfull\s*text\b"
    r"|\bmethods\b|\bresults\b|\bdiscussion\b|\bsupp(?:lementary)?\.?\b|§"
    r"|第\s*[0-9一二三四五六七八九十]+\s*[节章页]|表\s*\d|图\s*\d|方法|结果|附录",
    re.IGNORECASE,
)
STUB_CELL_RE = re.compile(
    r"^(?:[-–—./•*]+|(?:n/?a|tbd|todo|none|null|unknown|see\s+paper|see\s+table|待补充|待核实|无|略)"
    r"(?:[\s:(\[]*\d*[\)\]]*)?)$",
    re.IGNORECASE,
)
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.MULTILINE)
REF_HEADING_RE = re.compile(r"^##\s+(?:参考文献|References)\s*$", re.MULTILINE)
NEXT_H2_RE = re.compile(r"^##\s+\S", re.MULTILINE)
ABBREV_DOT_RE = re.compile(
    r"\b(?:e\.g|i\.e|et\s+al|vs|cf|fig|figs|sec|secs|pp|vol|no|dr|prof|inc|ltd)\.",
    re.IGNORECASE,
)
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?\n]+|\.(?=\s+|$)")
SYS_CLAIM_RE = re.compile(
    r"\bprisma(?!-(?:traice|ai)\b)\b|\bsystematic\s+review\b|系统综述|系统性综述|数据库穷尽",
    re.IGNORECASE,
)
PRISMA_DOMAIN_ENTITY_RE = re.compile(
    r"\bPRISMA\s*(?:25|satellite|mission|spacecraft|flight|orbit|imagery|images?|dataset|hyperspectral"
    r"|卫星|在轨|任务|实拍|真实在轨|飞行|影像|图像|高光谱)"
    r"|(?:张|颗|幅)\s*PRISMA\b",
    re.IGNORECASE,
)
AI_DISCLOSURE_HEADING_RE = re.compile(
    r"AI\s*辅助|人工复核|AI\s*使用声明|AI\s+Assistance|Human\s+Verification|Transparency\s+Disclosure|AI\s+Disclosure",
    re.IGNORECASE,
)
AI_DISCLOSURE_BODY_RE = re.compile(
    r"Cochrane[\s\-]+RAISE|PRISMA-AI|PRISMA-trAIce|human_verification_status"
    r"|人工复核|人类研究者.{0,12}(?:负责|复核|核验|审定)"
    r"|human\s+verif(?:ication|ied)|human\s+researchers?\s+(?:retain|remain)"
    r"|(?:本综述|本研究|本文).{0,24}(?:AI|大模型|智能体|LLM).{0,10}(?:辅助|协助|参与)"
    r"|(?:this|our)\s+(?:targeted\s+)?(?:evidence\s+|literature\s+)?review\s+(?:used|employed|was\s+assisted\s+by)",
    re.IGNORECASE,
)
NEGATION_RE = re.compile(
    r"\b(?:not|non-|never|neither|no|without|avoid|do\s+not|cannot|can't|rather\s+than|instead\s+of"
    r"|unlike|differ\w*|distinct|contrast\w*|contrary|short\s+of|lack\w*|absent|exclud\w*|disclaim\w*)\b"
    r"|不|非|未|无|并非|而非|有别于|区别|异于|避免|切勿|拒绝|免于|缺少|缺乏",
    re.IGNORECASE,
)

CORE_ERROR_ENUMS = {
    ("screening.csv", "final_decision"),
    ("screening.csv", "pass_a_decision"),
    ("screening.csv", "pass_b_decision"),
    ("evidence_table.csv", "evidence_strength"),
    ("bibliometrics.csv", "bibliometric_status"),
}
PAPER_SPECIFIC_EVIDENCE_COLS = (
    "datasets",
    "method",
    "comparators",
    "outcomes",
    "key_findings",
    "limitations",
    "citable_claim",
)


def cell(row: dict, column: str) -> str:
    """Return a stripped CSV value even if a malformed row has an empty cell."""
    return (row.get(column) or "").strip()


def normalize_doi(doi: str) -> str:
    return fold_doi(doi)


def normalize_col_text(text: str) -> str:
    cleaned = re.sub(
        r"^(?:method|methods|key\s*findings?|findings?|citable\s*claim|claim|limitations?|datasets?)\s*[:：\-]\s*",
        "",
        (text or "").strip(),
        flags=re.IGNORECASE,
    )
    return re.sub(r"[\W_]+", " ", cleaned.lower()).strip()


def draft_mentions_section(token: str, headings: list[str]) -> bool:
    tok = re.sub(r"^#+\s*", "", (token or "").strip()).strip()
    if not tok:
        return True
    tok_lower = tok.lower()
    sec_num_re = re.compile(rf"(?:^|\s){re.escape(tok)}(?:$|\.|\s|:|：)")
    for heading in headings:
        if sec_num_re.search(heading) or tok_lower in heading.lower():
            return True
    return False


def has_ai_disclosure_in_draft(prose_body: str, draft_headings: list[str]) -> bool:
    """Require either a dedicated disclosure heading or an explicit Cochrane-RAISE/PRISMA-trAIce disclosure sentence."""
    if any(AI_DISCLOSURE_HEADING_RE.search(h) for h in draft_headings):
        return True
    return bool(AI_DISCLOSURE_BODY_RE.search(strip_code(prose_body)))


def has_unnegated_systematic_claim(prose_body: str) -> str | None:
    cleaned_prose = ABBREV_DOT_RE.sub(lambda m: m.group(0).replace(".", "_"), strip_code(prose_body))
    for sentence in SENTENCE_SPLIT_RE.split(cleaned_prose):
        masked_sent = PRISMA_DOMAIN_ENTITY_RE.sub(" ", sentence)
        if SYS_CLAIM_RE.search(masked_sent) and not NEGATION_RE.search(sentence):
            return sentence.strip()[:90]
    return None


def read_rows(path: Path, fields: list[str], issues: list[dict]) -> list[dict]:
    if not path.exists():
        issues.append({"severity": "error", "file": path.name, "message": "missing required file"})
        return []
    try:
        text = read_text_with_fallback(path)
        reader = csv.DictReader(io.StringIO(text, newline=""))
        actual = reader.fieldnames or []
        missing = [field for field in fields if field not in actual]
        if missing:
            issues.append({"severity": "error", "file": path.name, "message": f"missing columns: {missing}"})
        return list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        issues.append({"severity": "error", "file": path.name, "message": f"cannot read CSV: {exc}"})
        return []


def unique_check(rows: list[dict], column: str, filename: str, issues: list[dict]) -> None:
    values = [cell(row, column) for row in rows if cell(row, column)]
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    if duplicates:
        issues.append({"severity": "error", "file": filename, "message": f"duplicate {column}: {sorted(duplicates)}"})


def strip_code(text: str) -> str:
    cleaned = FENCED_CODE_RE.sub(" ", text or "")
    return INLINE_CODE_RE.sub(" ", cleaned)


def _is_year_token(num: int, max_known_ref: int = 0) -> bool:
    return 1900 <= num <= 2099 and max_known_ref < 1900


def scan_citations(
    text: str,
    *,
    max_known_ref: int = 0,
    ignore_broad_threshold: int | None = None,
) -> tuple[set[int], list[tuple[str, str]]]:
    """Extract numeric citations and detect malformed ranges without code/link/year false positives."""
    cleaned = strip_code(text)
    values: set[int] = set()
    range_issues: list[tuple[str, str]] = []
    spans_to_mask: list[tuple[int, int]] = []

    for match in RANGE_RE.finditer(cleaned):
        start = int(match.group(1) or match.group(3))
        end = int(match.group(2) or match.group(4))
        raw = match.group(0)
        if _is_year_token(start, max_known_ref) and _is_year_token(end, max_known_ref):
            spans_to_mask.append(match.span())
            continue
        if start > end:
            range_issues.append(("error", f"reversed citation range: {raw}"))
            values.update((start, end))
        elif end - start > 100:
            range_issues.append(("warning", f"suspiciously wide citation range (>100): {raw}"))
            values.update((start, end))
        else:
            if ignore_broad_threshold is not None and (end - start + 1) > ignore_broad_threshold:
                spans_to_mask.append(match.span())
                continue
            values.update(range(start, end + 1))
        spans_to_mask.append(match.span())

    # Mask matched ranges so individual REF_RE doesn't re-add broad-masked endpoints
    if spans_to_mask:
        chars = list(cleaned)
        for s_idx, e_idx in spans_to_mask:
            for i in range(s_idx, e_idx):
                chars[i] = " "
        cleaned = "".join(chars)

    for match in REF_RE.finditer(cleaned):
        num = int(match.group(1))
        if _is_year_token(num, max_known_ref):
            continue
        values.add(num)

    return values, range_issues


def refs_in(text: str) -> set[int]:
    values, _ = scan_citations(text)
    return values


def expand_record_ids(expr: str, known_ids: set[str] | None = None) -> set[str]:
    ids: set[str] = set()
    if not expr:
        return ids
    if expr.strip().lower() in {"none", "n/a", "not_applicable", "0", "-"}:
        return ids

    def _resolve(prefix: str, num: int, width: int) -> str:
        candidate = f"{prefix}{num:0{width}d}" if width else f"{prefix}{num}"
        if known_ids and candidate not in known_ids:
            for pad in (2, 3, 0):
                alt = f"{prefix}{num:0{pad}d}" if pad else f"{prefix}{num}"
                if alt in known_ids:
                    return alt
        return candidate

    for token in re.split(r"[,;\s]+", expr.strip()):
        if not token:
            continue
        range_match = re.fullmatch(r"([A-Za-z]+)(\d+)\s*[–—-]\s*(?:[A-Za-z]+)?(\d+)", token)
        if range_match:
            prefix, s_raw, e_raw = range_match.group(1), range_match.group(2), range_match.group(3)
            start, end = int(s_raw), int(e_raw)
            width = len(s_raw) if s_raw.startswith("0") else 0
            if start <= end and end - start <= 500:
                for idx in range(start, end + 1):
                    ids.add(_resolve(prefix, idx, width))
            continue
        single_match = re.fullmatch(r"([A-Za-z]+)(\d+)", token)
        if single_match:
            prefix, n_raw = single_match.group(1), single_match.group(2)
            width = len(n_raw) if n_raw.startswith("0") else 0
            ids.add(_resolve(prefix, int(n_raw), width))
    return ids


def split_draft_sections(draft_text: str) -> tuple[str, str | None]:
    match = REF_HEADING_RE.search(draft_text)
    if not match:
        return draft_text, None
    prose_body = draft_text[: match.start()]
    after = draft_text[match.end() :]
    next_h2 = NEXT_H2_RE.search(after)
    if next_h2:
        ref_section = after[: next_h2.start()]
        prose_body = prose_body + "\n" + after[next_h2.start() :]
    else:
        ref_section = after
    return prose_body, ref_section


def validate_enums(
    rows: list[dict],
    filename: str,
    id_col: str,
    issues: list[dict],
) -> None:
    col_enums = ENUM_SCHEMAS.get(filename, {})
    for idx, row in enumerate(rows, start=1):
        row_label = cell(row, id_col) or f"row {idx}"
        for col, allowed in col_enums.items():
            val = cell(row, col)
            if not val:
                continue
            if val not in allowed:
                severity = "error" if (filename, col) in CORE_ERROR_ENUMS else "warning"
                issues.append(
                    {
                        "severity": severity,
                        "file": filename,
                        "message": f"{row_label} has invalid {col}='{val}' (allowed: {sorted(allowed)})",
                    }
                )


def check_ref_column_group(
    text: str,
    ref_numbers: set[int],
    max_ref: int,
    filename: str,
    row_label: str,
    issues: list[dict],
) -> set[int]:
    mentioned, range_issues = scan_citations(text, max_known_ref=max_ref)
    for sev, msg in range_issues:
        issues.append({"severity": sev, "file": filename, "message": f"{row_label}: {msg}"})
    unknown = sorted(mentioned - ref_numbers)
    if unknown:
        issues.append({"severity": "error", "file": filename, "message": f"{row_label} cites unknown refs: {unknown}"})
    return mentioned


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir")
    parser.add_argument("--output", help="Report path; defaults to review_lint_report.json in the project")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Upgrade missing or incomplete Cochrane RAISE 2026 / PRISMA-AI disclosures and sync drift to errors",
    )
    parser.add_argument(
        "--blind-audit",
        action="store_true",
        help="Run blank-context deterministic audit mode with on-disk SHA-256 artifact manifest and datapackage integrity check",
    )
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    issues: list[dict] = []
    if (project / "claim_confidence.csv").exists():
        issues.append(
            {
                "severity": "warning",
                "file": "claim_confidence.csv",
                "message": "obsolete v2 file 'claim_confidence.csv' present; run scripts/migrate_v2_to_v3.py to upgrade to v3.0",
            }
        )
    rows: dict[str, list[dict]] = {}
    for filename, fields in CSV_SCHEMAS.items():
        if filename in OPTIONAL_FILES and not (project / filename).exists():
            rows[filename] = []
            continue
        rows[filename] = read_rows(project / filename, fields, issues)
    for filename in ("metadata.json", "review_draft.md"):
        if not (project / filename).exists():
            issues.append({"severity": "error", "file": filename, "message": "missing required file"})

    screening = rows["screening.csv"]
    evidence = rows["evidence_table.csv"]
    reference_map = rows["reference_map.csv"]
    claims = rows["claim_registry.csv"]
    search_log = rows["search_log.csv"]
    comparisons = rows["comparison_matrix.csv"]
    conflicts = rows["conflict_matrix.csv"]
    routes = rows["evidence_matrix_by_route.csv"]
    coverage_audit = rows["coverage_audit.csv"]
    bibliometrics = rows.get("bibliometrics.csv", [])

    # 1. Primary key uniqueness checks across all tables
    unique_check(screening, "record_id", "screening.csv", issues)
    unique_check(evidence, "record_id", "evidence_table.csv", issues)
    unique_check(evidence, "ref_no", "evidence_table.csv", issues)
    unique_check(reference_map, "ref_no", "reference_map.csv", issues)
    unique_check(reference_map, "record_id", "reference_map.csv", issues)
    unique_check(claims, "claim_id", "claim_registry.csv", issues)
    unique_check(search_log, "search_id", "search_log.csv", issues)
    unique_check(comparisons, "comparison_id", "comparison_matrix.csv", issues)
    unique_check(conflicts, "conflict_id", "conflict_matrix.csv", issues)
    unique_check(routes, "route_id", "evidence_matrix_by_route.csv", issues)
    unique_check(routes, "technical_route", "evidence_matrix_by_route.csv", issues)
    unique_check(bibliometrics, "record_id", "bibliometrics.csv", issues)

    seen_cov_keys: set[tuple[str, str]] = set()
    dup_cov_keys: set[str] = set()
    for row in coverage_audit:
        key = (cell(row, "dimension"), cell(row, "value"))
        if key[0] or key[1]:
            if key in seen_cov_keys:
                dup_cov_keys.add(f"{key[0]}:{key[1]}")
            seen_cov_keys.add(key)
    if dup_cov_keys:
        issues.append(
            {
                "severity": "error",
                "file": "coverage_audit.csv",
                "message": f"duplicate (dimension, value) rows: {sorted(dup_cov_keys)}",
            }
        )

    # 2. Controlled vocabulary checks
    id_columns = {
        "screening.csv": "record_id",
        "evidence_table.csv": "record_id",
        "reference_map.csv": "record_id",
        "claim_registry.csv": "claim_id",
        "search_log.csv": "search_id",
        "comparison_matrix.csv": "comparison_id",
        "conflict_matrix.csv": "conflict_id",
        "evidence_matrix_by_route.csv": "route_id",
        "bibliometrics.csv": "record_id",
    }
    for filename, id_col in id_columns.items():
        if rows.get(filename):
            validate_enums(rows[filename], filename, id_col, issues)

    # 3. Screening consistency, DOI/arXiv/OpenReview syntax, duplicate/version gates, and author placeholder checks
    kept_study_ids: dict[str, list[str]] = {}
    kept_dois: dict[str, list[str]] = {}
    kept_arxiv_ids: dict[str, list[str]] = {}
    kept_openreview_ids: dict[str, list[str]] = {}
    for idx, row in enumerate(screening, start=1):
        rec_id = cell(row, "record_id") or f"row {idx}"
        decision = cell(row, "final_decision")
        if not decision:
            issues.append({"severity": "error", "file": "screening.csv", "message": f"{rec_id} is missing final_decision"})

        pass_a = cell(row, "pass_a_decision")
        pass_b = cell(row, "pass_b_decision")
        if decision == "keep":
            if (pass_a and pass_a != "keep") or (pass_b and pass_b != "keep"):
                issues.append(
                    {
                        "severity": "error",
                        "file": "screening.csv",
                        "message": f"{rec_id} has final_decision='keep' but pass_a='{pass_a}', pass_b='{pass_b}'",
                    }
                )
            ver_rel = cell(row, "version_relation")
            if ver_rel in {"duplicate", "preprint_of_published"}:
                issues.append(
                    {
                        "severity": "error",
                        "file": "screening.csv",
                        "message": (
                            f"{rec_id} is marked final_decision='keep' despite version_relation='{ver_rel}'; "
                            "exclude duplicates and superseded preprints to prevent double counting"
                        ),
                    }
                )
            sid = cell(row, "study_id")
            if sid:
                kept_study_ids.setdefault(sid, []).append(rec_id)
            norm_doi = normalize_doi(cell(row, "doi"))
            if norm_doi:
                kept_dois.setdefault(norm_doi, []).append(rec_id)
            raw_ax = cell(row, "arxiv_id")
            if raw_ax:
                base_ax = re.sub(r"v\d+$", "", raw_ax, flags=re.IGNORECASE).lower()
                kept_arxiv_ids.setdefault(base_ax, []).append(rec_id)
            raw_or = cell(row, "openreview_id")
            if raw_or:
                kept_openreview_ids.setdefault(raw_or, []).append(rec_id)
        elif decision == "exclude":
            if pass_a == "exclude" and pass_b == "exclude":
                issues.append(
                    {
                        "severity": "warning",
                        "file": "screening.csv",
                        "message": (
                            f"{rec_id} marks both pass_a_decision and pass_b_decision as 'exclude'; "
                            "use pass_b_decision='not_applicable' when excluded in Pass A, or pass_a_decision='keep' when excluded in Pass B"
                        ),
                    }
                )
            elif pass_a == "keep" and pass_b == "keep":
                issues.append(
                    {
                        "severity": "error",
                        "file": "screening.csv",
                        "message": f"{rec_id} has final_decision='exclude' despite pass_a='keep' and pass_b='keep'",
                    }
                )
            if not cell(row, "screening_reason") and not cell(row, "pass_a_reason"):
                issues.append({"severity": "warning", "file": "screening.csv", "message": f"{rec_id} excluded without a screening reason"})
            elif pass_b == "exclude" and not cell(row, "screening_reason"):
                issues.append({"severity": "warning", "file": "screening.csv", "message": f"{rec_id} excluded without a screening reason"})

        if not cell(row, "candidate_source"):
            issues.append({"severity": "warning", "file": "screening.csv", "message": f"{rec_id} has no candidate_source"})

        authors = cell(row, "authors")
        if authors and PLACEHOLDER_AUTHOR_RE.search(authors):
            sev = "error" if decision == "keep" else "warning"
            issues.append(
                {
                    "severity": sev,
                    "file": "screening.csv",
                    "message": f"{rec_id} uses placeholder authors ('{authors}'); record verified author names",
                }
            )

        doi = cell(row, "doi")
        if doi and not DOI_RE.match(doi):
            issues.append({"severity": "error", "file": "screening.csv", "message": f"{rec_id} has malformed DOI: {doi}"})

        arxiv_id = cell(row, "arxiv_id")
        if arxiv_id and not ARXIV_ID_RE.match(arxiv_id):
            issues.append(
                {
                    "severity": "error",
                    "file": "screening.csv",
                    "message": f"{rec_id} has malformed arxiv_id: {arxiv_id} (expected bare ID like '2409.13740')",
                }
            )

        openreview_id = cell(row, "openreview_id")
        if openreview_id and not OPENREVIEW_ID_RE.match(openreview_id):
            issues.append(
                {
                    "severity": "error",
                    "file": "screening.csv",
                    "message": f"{rec_id} has malformed openreview_id: {openreview_id}",
                }
            )

    dup_kept_studies = {sid: recs for sid, recs in kept_study_ids.items() if len(recs) > 1}
    if dup_kept_studies:
        issues.append(
            {
                "severity": "error",
                "file": "screening.csv",
                "message": f"duplicate study_id among kept records (double counting): {dup_kept_studies}",
            }
        )
    dup_kept_dois = {d: recs for d, recs in kept_dois.items() if len(recs) > 1}
    if dup_kept_dois:
        issues.append(
            {
                "severity": "error",
                "file": "screening.csv",
                "message": f"duplicate DOI among kept records (double counting): {dup_kept_dois}",
            }
        )
    dup_kept_arxiv = {a: recs for a, recs in kept_arxiv_ids.items() if len(recs) > 1}
    if dup_kept_arxiv:
        issues.append(
            {
                "severity": "error",
                "file": "screening.csv",
                "message": f"duplicate arxiv_id among kept records (double counting): {dup_kept_arxiv}",
            }
        )
    dup_kept_or = {o: recs for o, recs in kept_openreview_ids.items() if len(recs) > 1}
    if dup_kept_or:
        issues.append(
            {
                "severity": "error",
                "file": "screening.csv",
                "message": f"duplicate openreview_id among kept records (double counting): {dup_kept_or}",
            }
        )

    screening_by_id = {cell(row, "record_id"): row for row in screening if cell(row, "record_id")}
    all_screening_ids = set(screening_by_id)
    keep_ids = {cell(row, "record_id") for row in screening if cell(row, "final_decision") == "keep"}
    evidence_ids = {cell(row, "record_id") for row in evidence if cell(row, "record_id")}

    missing_evidence = sorted(keep_ids - evidence_ids)
    if missing_evidence:
        issues.append({"severity": "error", "file": "evidence_table.csv", "message": f"kept records missing evidence: {missing_evidence}"})

    unknown_evidence = sorted(evidence_ids - keep_ids)
    if unknown_evidence:
        issues.append({"severity": "error", "file": "evidence_table.csv", "message": f"evidence for non-kept records: {unknown_evidence}"})

    map_ids = {cell(row, "record_id") for row in reference_map if cell(row, "record_id")}
    unknown_map = sorted(map_ids - keep_ids)
    if unknown_map:
        issues.append({"severity": "error", "file": "reference_map.csv", "message": f"references for non-kept records: {unknown_map}"})
    missing_map = sorted(keep_ids - map_ids)
    if missing_map:
        issues.append({"severity": "error", "file": "reference_map.csv", "message": f"kept records missing reference mapping: {missing_map}"})

    # 4. Search log provenance checks
    if screening and not search_log:
        issues.append({"severity": "warning", "file": "search_log.csv", "message": "screening has candidates but search_log.csv is empty"})
    elif search_log:
        logged_ids: set[str] = set()
        for row in search_log:
            logged_ids |= expand_record_ids(cell(row, "records_exported_or_added"), all_screening_ids)
        if logged_ids:
            unknown_logged = sorted(logged_ids - all_screening_ids)
            if unknown_logged:
                issues.append(
                    {
                        "severity": "error",
                        "file": "search_log.csv",
                        "message": f"records_exported_or_added cites unknown record_ids: {unknown_logged}",
                    }
                )
            unlogged = sorted(all_screening_ids - logged_ids)
            if unlogged:
                issues.append(
                    {
                        "severity": "warning",
                        "file": "search_log.csv",
                        "message": f"screening records missing from search_log.csv records_exported_or_added: {unlogged}",
                    }
                )
        elif len(screening) >= 2:
            issues.append(
                {
                    "severity": "warning",
                    "file": "search_log.csv",
                    "message": "search_log.csv has no records_exported_or_added values linking queries to screening record_ids",
                }
            )

    # 5. Evidence table boundary, locator, cross-table sync, quality decoupling, and anti-boilerplate checks
    cloned_mkc_rows: list[str] = []
    pairwise_cloned_rows: list[str] = []
    stub_cell_rows: list[str] = []
    strength_by_ref: dict[int, str] = {}
    quality_by_ref: dict[int, str] = {}
    for idx, row in enumerate(evidence, start=1):
        rec_id = cell(row, "record_id") or f"row {idx}"
        ev_ref_no = cell(row, "ref_no")
        if not ev_ref_no:
            issues.append(
                {
                    "severity": "error",
                    "file": "evidence_table.csv",
                    "message": f"{rec_id} is missing ref_no (run scripts/sync_derived.py --assign-missing-refs)",
                }
            )
        else:
            ref_match = re.fullmatch(r"\[(\d+)\]", ev_ref_no)
            if not ref_match:
                issues.append({"severity": "error", "file": "evidence_table.csv", "message": f"{rec_id} has invalid ref_no: {ev_ref_no}"})
            else:
                ref_num = int(ref_match.group(1))
                if cell(row, "evidence_strength"):
                    strength_by_ref[ref_num] = cell(row, "evidence_strength")
                if cell(row, "methodological_quality"):
                    quality_by_ref[ref_num] = cell(row, "methodological_quality")

        strength = cell(row, "evidence_strength")
        locator = cell(row, "evidence_locator")
        sc_row = screening_by_id.get(rec_id, {})
        ft_status = cell(sc_row, "full_text_status")

        if not strength:
            issues.append({"severity": "error", "file": "evidence_table.csv", "message": f"{rec_id} is missing evidence_strength"})
        elif strength == "partial":
            checked = cell(row, "evidence_checked").lower()
            has_verified = bool(re.search(r"(?<!not_)\bverified\s*:", checked))
            has_not_verified = bool(re.search(r"\bnot_verified\s*:", checked))
            if not has_verified or not has_not_verified:
                issues.append({"severity": "warning", "file": "evidence_table.csv", "message": f"{rec_id} partial evidence should separate verified and not_verified"})
        elif strength == "strong":
            if ft_status in {"abstract_only", "metadata_only", "not_checked"}:
                issues.append(
                    {
                        "severity": "error",
                        "file": "evidence_table.csv",
                        "message": (
                            f"{rec_id} is marked evidence_strength='strong' but screening.csv "
                            f"records full_text_status='{ft_status}'"
                        ),
                    }
                )
            elif ft_status == "partial_text":
                issues.append(
                    {
                        "severity": "warning",
                        "file": "evidence_table.csv",
                        "message": (
                            f"{rec_id} is marked evidence_strength='strong' while screening.csv "
                            "records full_text_status='partial_text'; confirm full method and results were checked"
                        ),
                    }
                )
            if locator:
                if ABSTRACT_LOCATOR_RE.search(locator) and not FULLTEXT_LOCATOR_RE.search(locator):
                    issues.append(
                        {
                            "severity": "error",
                            "file": "evidence_table.csv",
                            "message": (
                                f"{rec_id} is marked 'strong' but evidence_locator ('{locator}') only cites "
                                "abstract/highlights/metadata without full-text section, page, table, or figure locators"
                            ),
                        }
                    )
                elif not FULLTEXT_LOCATOR_RE.search(locator):
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "evidence_table.csv",
                            "message": (
                                f"{rec_id} is marked 'strong' but evidence_locator ('{locator}') lacks a concrete "
                                "full-text section, page, table, or figure anchor"
                            ),
                        }
                    )

        if not locator:
            issues.append({"severity": "warning", "file": "evidence_table.csv", "message": f"{rec_id} has no evidence_locator"})

        m_txt, kf_txt, cc_txt = cell(row, "method"), cell(row, "key_findings"), cell(row, "citable_claim")
        if m_txt and m_txt == kf_txt == cc_txt:
            cloned_mkc_rows.append(rec_id)
        else:
            m_norm, kf_norm, cc_norm = normalize_col_text(m_txt), normalize_col_text(kf_txt), normalize_col_text(cc_txt)
            for n1, v1, n2, v2 in (
                ("method", m_norm, "key_findings", kf_norm),
                ("key_findings", kf_norm, "citable_claim", cc_norm),
                ("method", m_norm, "citable_claim", cc_norm),
            ):
                if v1 and v2 and len(v1) >= 12 and len(v2) >= 12:
                    if v1 == v2 or SequenceMatcher(None, v1, v2).ratio() >= 0.90:
                        pairwise_cloned_rows.append(f"{rec_id}({n1}~{n2})")
                        break

        stub_cols = [col for col in PAPER_SPECIFIC_EVIDENCE_COLS if cell(row, col) and STUB_CELL_RE.fullmatch(cell(row, col))]
        if stub_cols:
            stub_cell_rows.append(f"{rec_id}:{','.join(stub_cols)}")

    if cloned_mkc_rows:
        issues.append(
            {
                "severity": "warning",
                "file": "evidence_table.csv",
                "message": (
                    f"{len(cloned_mkc_rows)}/{len(evidence)} rows duplicate identical text across "
                    f"method, key_findings, and citable_claim (e.g. {cloned_mkc_rows[:5]})"
                ),
            }
        )
    if pairwise_cloned_rows:
        issues.append(
            {
                "severity": "warning",
                "file": "evidence_table.csv",
                "message": (
                    f"{len(pairwise_cloned_rows)}/{len(evidence)} rows near-duplicate text across paired analytical "
                    f"columns (e.g. {pairwise_cloned_rows[:5]}); keep method, key_findings, and citable_claim distinct"
                ),
            }
        )
    if stub_cell_rows:
        issues.append(
            {
                "severity": "warning",
                "file": "evidence_table.csv",
                "message": (
                    f"{len(stub_cell_rows)}/{len(evidence)} rows use stub/placeholder tokens ('-', 'N/A', 'TBD', 'See paper') "
                    f"in analytical columns (e.g. {stub_cell_rows[:5]})"
                ),
            }
        )

    if len(evidence) >= 4:
        for col in PAPER_SPECIFIC_EVIDENCE_COLS:
            non_empty = [normalize_col_text(cell(r, col)) for r in evidence if cell(r, col)]
            if len(non_empty) >= 4:
                top_val, top_cnt = Counter(non_empty).most_common(1)[0]
                if top_val and top_cnt == len(non_empty):
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "evidence_table.csv",
                            "message": f"column '{col}' repeats identical boilerplate text across all {len(non_empty)} rows",
                        }
                    )
                elif top_val and top_cnt >= 4 and (top_cnt / len(non_empty)) >= 0.75:
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "evidence_table.csv",
                            "message": f"column '{col}' repeats near-identical boilerplate text across {top_cnt}/{len(non_empty)} rows",
                        }
                    )

    if len(evidence) >= 5:
        strong_q_list = [cell(r, "methodological_quality") for r in evidence if cell(r, "evidence_strength") == "strong" and cell(r, "methodological_quality")]
        partial_q_list = [cell(r, "methodological_quality") for r in evidence if cell(r, "evidence_strength") == "partial" and cell(r, "methodological_quality")]
        strong_quals = set(strong_q_list)
        partial_quals = set(partial_q_list)
        if len(strong_quals) == 1 and len(partial_quals) == 1 and strong_quals != partial_quals:
            issues.append(
                {
                    "severity": "warning",
                    "file": "evidence_table.csv",
                    "message": (
                        "methodological_quality is 100% collinear with evidence_strength across all rows; "
                        "evaluate study design quality independently of full-text availability"
                    ),
                }
            )
        elif len(strong_q_list) >= 2 and len(partial_q_list) >= 2:
            s_top, s_cnt = Counter(strong_q_list).most_common(1)[0]
            p_top, p_cnt = Counter(partial_q_list).most_common(1)[0]
            total_paired = len(strong_q_list) + len(partial_q_list)
            if s_top != p_top and ((s_cnt + p_cnt) / total_paired) >= 0.83:
                issues.append(
                    {
                        "severity": "warning",
                        "file": "evidence_table.csv",
                        "message": (
                            f"methodological_quality is nearly collinear ({s_cnt + p_cnt}/{total_paired} rows) with "
                            "evidence_strength; evaluate study design quality independently of full-text availability"
                        ),
                    }
                )

    # 6. Reference map numbering and field-sync checks
    ref_numbers: set[int] = set()
    for idx, row in enumerate(reference_map, start=1):
        rm_label = cell(row, "record_id") or f"row {idx}"
        rm_ref = cell(row, "ref_no")
        match = re.fullmatch(r"\[(\d+)\]", rm_ref)
        if match:
            ref_numbers.add(int(match.group(1)))
        elif rm_ref:
            issues.append({"severity": "error", "file": "reference_map.csv", "message": f"{rm_label} has invalid ref_no: {row.get('ref_no')}"})
        else:
            issues.append({"severity": "error", "file": "reference_map.csv", "message": f"{rm_label} is missing ref_no"})
    max_ref = max(ref_numbers) if ref_numbers else 0

    sync_sev = "error" if args.strict else "warning"
    map_row_by_record = {cell(row, "record_id"): row for row in reference_map if cell(row, "record_id")}
    for row in evidence:
        record_id = cell(row, "record_id")
        map_row = map_row_by_record.get(record_id)
        if map_row is None:
            issues.append({"severity": "error", "file": "reference_map.csv", "message": f"{record_id} missing from reference_map"})
            continue
        mapped_ref = cell(map_row, "ref_no")
        if mapped_ref != cell(row, "ref_no"):
            issues.append({"severity": "error", "file": "reference_map.csv", "message": f"{record_id} ref_no mismatch: evidence={cell(row, 'ref_no')}, map={mapped_ref}"})
        for shared_ev_col in ("cite_key", "evidence_strength", "methodological_quality"):
            ev_val, mp_val = cell(row, shared_ev_col), cell(map_row, shared_ev_col)
            if ev_val and mp_val and ev_val != mp_val:
                issues.append(
                    {
                        "severity": sync_sev,
                        "file": "reference_map.csv",
                        "message": f"{record_id} {shared_ev_col} differs from evidence_table.csv (run scripts/sync_derived.py)",
                    }
                )
        sc_row = screening_by_id.get(record_id)
        if sc_row:
            for shared_sc_col in ("study_id", "title", "authors", "year", "venue", "doi", "arxiv_id", "openreview_id", "source_url"):
                sc_val, mp_val = cell(sc_row, shared_sc_col), cell(map_row, shared_sc_col)
                if (sc_val or mp_val) and sc_val != mp_val:
                    issues.append(
                        {
                            "severity": sync_sev,
                            "file": "reference_map.csv",
                            "message": f"{record_id} {shared_sc_col} differs from screening.csv (run scripts/sync_derived.py)",
                        }
                    )

    # Pre-read draft text so claim_registry section checks and empty-synthesis gates can inspect headings/prose
    draft_path = project / "review_draft.md"
    draft_text = ""
    draft_read_error: str | None = None
    prose_body = ""
    ref_section: str | None = None
    prose_cited: set[int] = set()
    draft_headings: list[str] = []
    if draft_path.exists():
        try:
            draft_text = draft_path.read_text(encoding="utf-8")
            prose_body, ref_section = split_draft_sections(draft_text)
            prose_cited, _ = scan_citations(prose_body, max_known_ref=max_ref)
            draft_headings = [m.group(1).strip() for m in HEADING_RE.finditer(prose_body)]
        except (OSError, UnicodeError) as exc:
            draft_read_error = str(exc)

    non_heading_lines = [ln for ln in prose_body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    draft_has_content = bool(prose_cited or len(non_heading_lines) >= 2)

    # 7. Comparison, conflict, route matrices, and claim registry/confidence checks
    for row in comparisons:
        comp_id = cell(row, "comparison_id") or "comparison row"
        for column in ("ref_a", "ref_b"):
            check_ref_column_group(cell(row, column), ref_numbers, max_ref, "comparison_matrix.csv", f"{comp_id}.{column}", issues)

    for row in conflicts:
        conf_id = cell(row, "conflict_id") or "conflict row"
        combined = " ".join(cell(row, key) for key in ("evidence_for", "evidence_against_or_boundary"))
        check_ref_column_group(combined, ref_numbers, max_ref, "conflict_matrix.csv", conf_id, issues)

    if len(keep_ids) >= 3 and not comparisons and not conflicts:
        issues.append(
            {
                "severity": "warning",
                "file": "comparison_matrix.csv",
                "message": "multiple kept records exist but both comparison_matrix.csv and conflict_matrix.csv are empty",
            }
        )

    if routes:
        route_refs: set[int] = set()
        defined_routes = {cell(row, "technical_route") for row in routes if cell(row, "technical_route")}
        for row in routes:
            r_id = cell(row, "route_id") or "route row"
            route_refs |= check_ref_column_group(cell(row, "included_refs"), ref_numbers, max_ref, "evidence_matrix_by_route.csv", r_id, issues)
        missing_in_routes = sorted(ref_numbers - route_refs)
        if missing_in_routes:
            issues.append(
                {
                    "severity": "warning",
                    "file": "evidence_matrix_by_route.csv",
                    "message": f"kept refs omitted from all technical routes: {missing_in_routes}",
                }
            )
        unaligned_ev_routes = sorted(
            {
                f"{cell(r, 'record_id')}:{cell(r, 'technical_route')}"
                for r in evidence
                if cell(r, "technical_route") and cell(r, "technical_route") not in defined_routes
            }
        )
        if unaligned_ev_routes:
            issues.append(
                {
                    "severity": "warning",
                    "file": "evidence_matrix_by_route.csv",
                    "message": (
                        f"{len(unaligned_ev_routes)} evidence_table.csv rows use technical_route names "
                        f"not matching evidence_matrix_by_route.csv (e.g. {unaligned_ev_routes[:3]})"
                    ),
                }
            )
    elif len(keep_ids) >= 2:
        issues.append(
            {
                "severity": "warning",
                "file": "evidence_matrix_by_route.csv",
                "message": "multiple kept records exist but evidence_matrix_by_route.csv is empty",
            }
        )

    if len(keep_ids) >= 2 and not claims:
        issues.append(
            {
                "severity": "error" if draft_has_content else "warning",
                "file": "claim_registry.csv",
                "message": "multiple kept records exist but claim_registry.csv is empty; register traceable synthesis claims",
            }
        )

    for row in claims:
        c_id = cell(row, "claim_id") or "claim row"
        combined = " ".join(cell(row, key) for key in ("supporting_refs", "contradicting_refs", "evidence_locators"))
        check_ref_column_group(combined, ref_numbers, max_ref, "claim_registry.csv", c_id, issues)
        loc = cell(row, "evidence_locators")
        if not loc or GENERIC_LOCATOR_RE.search(loc):
            issues.append(
                {
                    "severity": "warning",
                    "file": "claim_registry.csv",
                    "message": f"{c_id} has empty or generic evidence_locators ('{loc}'); record concrete '[ref] section/page/table' locators",
                }
            )
        ctype = cell(row, "claim_type")
        if ctype == "conflict" and not cell(row, "contradicting_refs") and not cell(row, "boundary_conditions"):
            issues.append(
                {
                    "severity": "warning",
                    "file": "claim_registry.csv",
                    "message": f"{c_id} has claim_type='conflict' without contradicting_refs or boundary_conditions",
                }
            )
        # Semantic partial_dependency & confidence consistency check
        sup_refs, _ = scan_citations(cell(row, "supporting_refs"), max_known_ref=max_ref)
        known_sup = [r for r in sup_refs if r in strength_by_ref]
        if known_sup and ctype != "coverage":
            n_sup_partial = sum(1 for r in known_sup if strength_by_ref[r] == "partial")
            pdep = cell(row, "partial_dependency")
            conf = cell(row, "confidence")
            if n_sup_partial == len(known_sup) and pdep == "none":
                issues.append(
                    {
                        "severity": "error",
                        "file": "claim_registry.csv",
                        "message": (
                            f"{c_id} is supported exclusively by partial studies ({sorted(known_sup)}) "
                            "but declares partial_dependency='none'"
                        ),
                    }
                )
            elif n_sup_partial > 0 and pdep == "none":
                issues.append(
                    {
                        "severity": "warning",
                        "file": "claim_registry.csv",
                        "message": f"{c_id} includes partial supporting studies but declares partial_dependency='none'",
                    }
                )
            if n_sup_partial == len(known_sup) and conf == "high":
                issues.append(
                    {
                        "severity": "warning",
                        "file": "claim_registry.csv",
                        "message": f"{c_id} is supported exclusively by partial studies but declares confidence='{conf}'",
                    }
                )
            known_q = [quality_by_ref[r] for r in known_sup if r in quality_by_ref]
            if (
                known_q
                and len(known_q) == len(known_sup)
                and all(q in {"low", "unclear"} for q in known_q)
                and conf == "high"
            ):
                issues.append(
                    {
                        "severity": "warning",
                        "file": "claim_registry.csv",
                        "message": (
                            f"{c_id} is supported exclusively by low/unclear methodological_quality studies "
                            f"({sorted(known_sup)}) but declares confidence='high' (GRADE downgrade expected)"
                        ),
                    }
                )
        draft_sec = cell(row, "draft_section")
        if draft_sec and len(draft_headings) >= 2:
            sec_tokens = [tok.strip() for tok in re.split(r"[,;，；]", draft_sec) if tok.strip()]
            missing_secs = [tok for tok in sec_tokens if not draft_mentions_section(tok, draft_headings)]
            if missing_secs:
                issues.append(
                    {
                        "severity": "warning",
                        "file": "claim_registry.csv",
                        "message": f"{c_id} draft_section '{draft_sec}' references section(s) not found in review_draft.md headings: {missing_secs}",
                    }
                )

    actual_strong = sum(1 for row in evidence if cell(row, "evidence_strength") == "strong")
    actual_partial = sum(1 for row in evidence if cell(row, "evidence_strength") == "partial")
    if len(claims) >= 3 and actual_partial > 0:
        sens_vals = [cell(r, "sensitivity_without_partial") for r in claims if cell(r, "sensitivity_without_partial")]
        if len(sens_vals) >= 3 and len(set(sens_vals)) == 1:
            issues.append(
                {
                    "severity": "warning",
                    "file": "claim_registry.csv",
                    "message": "all claim rows copy identical sensitivity_without_partial text; assess claim-specific sensitivity",
                }
            )

    # 8. Coverage audit reconciliation
    if coverage_audit:
        by_dim: dict[str, list[dict]] = {}
        for idx, row in enumerate(coverage_audit, start=1):
            dim = cell(row, "dimension") or f"row_{idx}"
            by_dim.setdefault(dim, []).append(row)
            try:
                n_rec = int(cell(row, "n_records"))
                n_kp = int(cell(row, "n_keep"))
                n_st = int(cell(row, "n_strong"))
                n_pt = int(cell(row, "n_partial"))
                sh = float(cell(row, "share_keep") or "0")
            except ValueError as exc:
                issues.append({"severity": "error", "file": "coverage_audit.csv", "message": f"row {idx} ({dim}) has non-numeric count/share: {exc}"})
                continue
            if min(n_rec, n_kp, n_st, n_pt) < 0 or sh < 0:
                issues.append({"severity": "error", "file": "coverage_audit.csv", "message": f"row {idx} ({dim}) has negative count/share"})
            if n_st + n_pt != n_kp:
                issues.append(
                    {
                        "severity": "error",
                        "file": "coverage_audit.csv",
                        "message": f"{dim}={cell(row, 'value')}: n_strong ({n_st}) + n_partial ({n_pt}) != n_keep ({n_kp})",
                    }
                )
            if n_kp > n_rec:
                issues.append(
                    {
                        "severity": "error",
                        "file": "coverage_audit.csv",
                        "message": f"{dim}={cell(row, 'value')}: n_keep ({n_kp}) > n_records ({n_rec})",
                    }
                )

        for dim, dim_rows in by_dim.items():
            try:
                sum_rec = sum(int(cell(r, "n_records")) for r in dim_rows)
                sum_kp = sum(int(cell(r, "n_keep")) for r in dim_rows)
                sum_st = sum(int(cell(r, "n_strong")) for r in dim_rows)
                sum_pt = sum(int(cell(r, "n_partial")) for r in dim_rows)
                sum_sh = sum(float(cell(r, "share_keep") or "0") for r in dim_rows)
            except ValueError:
                continue
            if sum_kp != len(keep_ids) or sum_st != actual_strong or sum_pt != actual_partial:
                issues.append(
                    {
                        "severity": "warning",
                        "file": "coverage_audit.csv",
                        "message": (
                            f"dimension '{dim}' sums (keep={sum_kp}, strong={sum_st}, partial={sum_pt}) "
                            f"differ from project totals (keep={len(keep_ids)}, strong={actual_strong}, partial={actual_partial})"
                        ),
                    }
                )
            if dim in {"publication_year", "venue", "venue_group", "document_type"} and sum_rec != len(screening):
                issues.append(
                    {
                        "severity": "warning",
                        "file": "coverage_audit.csv",
                        "message": f"dimension '{dim}' sum(n_records)={sum_rec} differs from screening candidate_count={len(screening)}",
                    }
                )
            if len(keep_ids) > 0 and abs(sum_sh - 1.0) > 0.02:
                issues.append(
                    {
                        "severity": "warning",
                        "file": "coverage_audit.csv",
                        "message": f"dimension '{dim}' sum(share_keep)={sum_sh:.3f} does not sum to ~1.0",
                    }
                )
    elif len(keep_ids) >= 2:
        issues.append(
            {
                "severity": "warning",
                "file": "coverage_audit.csv",
                "message": "multiple kept records exist but coverage_audit.csv is empty (run scripts/sync_derived.py)",
            }
        )

    # 9. Bibliometrics relational and semantic checks
    if bibliometrics:
        bio_ids = {cell(row, "record_id") for row in bibliometrics if cell(row, "record_id")}
        unknown_bio = sorted(bio_ids - keep_ids)
        if unknown_bio:
            issues.append({"severity": "error", "file": "bibliometrics.csv", "message": f"bibliometrics for non-kept records: {unknown_bio}"})
        missing_bio = sorted(keep_ids - bio_ids)
        if missing_bio:
            issues.append({"severity": "warning", "file": "bibliometrics.csv", "message": f"kept records missing bibliometrics: {missing_bio}"})
        for row in bibliometrics:
            rec_id = cell(row, "record_id") or "bibliometrics row"
            bio_ref = cell(row, "ref_no")
            map_row = map_row_by_record.get(rec_id)
            if map_row and bio_ref and bio_ref != cell(map_row, "ref_no"):
                issues.append(
                    {
                        "severity": "error",
                        "file": "bibliometrics.csv",
                        "message": f"{rec_id} ref_no mismatch: bibliometrics={bio_ref}, reference_map={cell(map_row, 'ref_no')}",
                    }
                )
            status = cell(row, "bibliometric_status")
            if not status:
                issues.append({"severity": "error", "file": "bibliometrics.csv", "message": f"{rec_id} is missing bibliometric_status"})
            vtype = cell(row, "venue_type").lower()
            jif = cell(row, "journal_impact_factor")
            cas = cell(row, "cas_quartile")
            ctier = cell(row, "conference_tier")
            citation = cell(row, "citation_count")
            if ("conference" in vtype or "workshop" in vtype) and (jif or cas):
                issues.append(
                    {
                        "severity": "error",
                        "file": "bibliometrics.csv",
                        "message": f"{rec_id} conference/workshop record must not populate journal_impact_factor or cas_quartile",
                    }
                )
            if status == "verified" and not any((jif, cas, ctier, citation)):
                issues.append(
                    {
                        "severity": "error",
                        "file": "bibliometrics.csv",
                        "message": f"{rec_id} has bibliometric_status='verified' but all metric fields are blank",
                    }
                )
            if jif:
                try:
                    jif_val = float(jif)
                    if not (0.0 < jif_val < 1000.0):
                        raise ValueError("out of plausible range")
                except ValueError:
                    issues.append(
                        {
                            "severity": "error",
                            "file": "bibliometrics.csv",
                            "message": f"{rec_id} has invalid journal_impact_factor: {jif}",
                        }
                    )
                if not cell(row, "impact_factor_source") or not cell(row, "impact_factor_year"):
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "bibliometrics.csv",
                            "message": f"{rec_id} has journal_impact_factor without impact_factor_source or impact_factor_year",
                        }
                    )
            if cas and not cell(row, "cas_quartile_source"):
                issues.append(
                    {
                        "severity": "warning",
                        "file": "bibliometrics.csv",
                        "message": f"{rec_id} has cas_quartile without cas_quartile_source",
                    }
                )
            if status == "not_applicable" and any((jif, cas, ctier, citation)):
                issues.append(
                    {
                        "severity": "warning",
                        "file": "bibliometrics.csv",
                        "message": (
                            f"{rec_id} has bibliometric_status='not_applicable' despite populated tier/metric fields; "
                            "use 'partial' when conference_tier is verified while citation_count is unverified"
                        ),
                    }
                )
            if citation and (not citation.isdigit() or int(citation) < 0):
                issues.append({"severity": "error", "file": "bibliometrics.csv", "message": f"{rec_id} has invalid citation_count: {citation}"})
            if citation and not cell(row, "citation_as_of"):
                issues.append({"severity": "warning", "file": "bibliometrics.csv", "message": f"{rec_id} has citation_count without citation_as_of"})

    # 10. Metadata JSON counts (fixing 0-bypass bug), year-window, systematic protocol, and final_year_complete check
    metadata: dict = {}
    metadata_path = project / "metadata.json"
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            meta_mode = metadata.get("search_mode")
            if meta_mode is not None and meta_mode not in {"targeted", "systematic"}:
                issues.append(
                    {
                        "severity": "error",
                        "file": "metadata.json",
                        "message": f"invalid search_mode='{meta_mode}' (allowed: ['systematic', 'targeted'])",
                    }
                )
            expected = {
                "candidate_count": len(screening),
                "keep_count": len(keep_ids),
                "exclude_count": sum(1 for row in screening if cell(row, "final_decision") == "exclude"),
                "strong_count": actual_strong,
                "partial_count": actual_partial,
            }
            for key, actual in expected.items():
                declared = metadata.get(key)
                if isinstance(declared, int) and declared != actual:
                    issues.append(
                        {
                            "severity": sync_sev,
                            "file": "metadata.json",
                            "message": f"{key}={declared} but current rows imply {actual} (run scripts/sync_derived.py)",
                        }
                    )
            start_year = metadata.get("start_year")
            end_year = metadata.get("end_year")
            if isinstance(start_year, int) and isinstance(end_year, int):
                for row in screening:
                    if cell(row, "final_decision") != "keep":
                        continue
                    yr_raw = cell(row, "year")
                    if yr_raw.isdigit() and (int(yr_raw) < start_year or int(yr_raw) > end_year):
                        rec_id = cell(row, "record_id") or "record"
                        issues.append(
                            {
                                "severity": "warning",
                                "file": "screening.csv",
                                "message": f"{rec_id} kept record year={yr_raw} falls outside metadata window {start_year}–{end_year}",
                            }
                        )
            cutoff_raw = metadata.get("cutoff_date")
            fyc = metadata.get("final_year_complete")
            if isinstance(end_year, int) and isinstance(cutoff_raw, str) and cutoff_raw and isinstance(fyc, bool):
                try:
                    cutoff = date.fromisoformat(cutoff_raw)
                    expected_fyc = cutoff.year > end_year or (
                        cutoff.year == end_year and cutoff.month == 12 and cutoff.day == 31
                    )
                    if fyc != expected_fyc:
                        issues.append(
                            {
                                "severity": "warning",
                                "file": "metadata.json",
                                "message": f"final_year_complete={fyc} contradicts end_year={end_year} and cutoff_date={cutoff_raw}",
                            }
                        )
                except ValueError:
                    issues.append({"severity": "error", "file": "metadata.json", "message": f"invalid cutoff_date: {cutoff_raw}"})

            if meta_mode == "systematic":
                non_sys_logs = [
                    cell(r, "search_id") or f"row {i}"
                    for i, r in enumerate(search_log, start=1)
                    if cell(r, "search_mode") and cell(r, "search_mode") != "systematic"
                ]
                if non_sys_logs:
                    issues.append(
                        {
                            "severity": "error",
                            "file": "search_log.csv",
                            "message": (
                                f"search_log rows {non_sys_logs} use non-systematic search_mode while "
                                "metadata.json declares search_mode='systematic'"
                            ),
                        }
                    )
                draft_sys_hit = has_unnegated_systematic_claim(prose_body) if draft_text else None
                if screening or draft_sys_hit:
                    if not metadata.get("inclusion_criteria") or not metadata.get("exclusion_criteria"):
                        issues.append(
                            {
                                "severity": "error",
                                "file": "metadata.json",
                                "message": (
                                    "systematic mode requires non-empty inclusion_criteria and exclusion_criteria "
                                    "before screening records or claiming PRISMA/systematic coverage"
                                ),
                            }
                        )
                    has_protocol_log = any(
                        cell(r, "query_or_seed") and cell(r, "hit_count")
                        for r in search_log
                    )
                    if not has_protocol_log:
                        issues.append(
                            {
                                "severity": "error",
                                "file": "search_log.csv",
                                "message": (
                                    "systematic mode requires reproducible search_log.csv entries with "
                                    "query_or_seed and hit_count"
                                ),
                            }
                        )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            issues.append({"severity": "error", "file": "metadata.json", "message": f"invalid JSON: {exc}"})

    # 11. Draft citations, narrow-citation coverage, rendered bibliography, and systematic-claim boundary
    if draft_path.exists():
        if draft_read_error is not None:
            issues.append({"severity": "error", "file": "review_draft.md", "message": f"cannot read draft: {draft_read_error}"})
        else:
            cited_all, draft_range_issues = scan_citations(draft_text, max_known_ref=max_ref)
            for sev, msg in draft_range_issues:
                issues.append({"severity": sev, "file": "review_draft.md", "message": msg})
            unknown = sorted(cited_all - ref_numbers)
            if unknown:
                issues.append({"severity": "error", "file": "review_draft.md", "message": f"draft cites unknown refs: {unknown}"})

            if len(ref_numbers) >= 2 and draft_has_content:
                uncited = sorted(ref_numbers - prose_cited)
                if uncited:
                    backtick_hint = ""
                    if re.search(r"`\[\d+\]`", prose_body):
                        backtick_hint = (
                            " (hint: detected backtick-wrapped citations like `[1]` in prose; "
                            "remove backticks so numeric citations parse as active references)"
                        )
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "review_draft.md",
                            "message": f"kept refs never cited in review_draft.md prose: {uncited}{backtick_hint}",
                        }
                    )
                elif len(ref_numbers) >= 5:
                    specific_cited, _ = scan_citations(
                        prose_body,
                        max_known_ref=max_ref,
                        ignore_broad_threshold=3,
                    )
                    masked_only = sorted(ref_numbers - specific_cited)
                    if masked_only:
                        issues.append(
                            {
                                "severity": "warning",
                                "file": "review_draft.md",
                                "message": (
                                    "kept refs only covered by broad multi-ref ranges (>3 refs) "
                                    f"and never cited specifically in prose: {masked_only}"
                                ),
                            }
                        )

                ref_list_cited = scan_citations(ref_section or "", max_known_ref=max_ref)[0] if ref_section else set()
                missing_bib = sorted(ref_numbers - ref_list_cited)
                if missing_bib:
                    issues.append(
                        {
                            "severity": "warning",
                            "file": "review_draft.md",
                            "message": (
                                f"review_draft.md is missing rendered reference list entries for {len(missing_bib)} kept refs "
                                "(run scripts/sync_derived.py)"
                            ),
                        }
                    )

            if metadata.get("search_mode", "targeted") == "targeted":
                sys_hit = has_unnegated_systematic_claim(prose_body)
                if sys_hit:
                    issues.append(
                        {
                            "severity": "error",
                            "file": "review_draft.md",
                            "message": (
                                "targeted review draft mentions systematic review / PRISMA / exhaustive coverage "
                                f"without explicit negation: '{sys_hit}'"
                            ),
                        }
                    )

    # 12. Cochrane RAISE 2026 / PRISMA-AI transparency disclosure checks (backward-compatible with PRISMA-trAIce)
    disc_sev = "error" if args.strict else "warning"
    if len(keep_ids) >= 1:
        if metadata_path.exists() and isinstance(metadata, dict) and metadata:
            disc = metadata.get("ai_assistance_disclosure")
            if not isinstance(disc, dict):
                issues.append(
                    {
                        "severity": disc_sev,
                        "file": "metadata.json",
                        "message": "missing ai_assistance_disclosure object (Cochrane RAISE 2026 / PRISMA-AI)",
                    }
                )
            else:
                model_val = str(disc.get("model_or_agent") or "").strip()
                if not model_val or STUB_CELL_RE.fullmatch(model_val):
                    issues.append(
                        {
                            "severity": disc_sev,
                            "file": "metadata.json",
                            "message": (
                                f"ai_assistance_disclosure.model_or_agent is empty or stub ('{model_val}'); "
                                "record the actual AI model or agent identifier"
                            ),
                        }
                    )
                hvs = str(disc.get("human_verification_status") or "").strip()
                if hvs not in HUMAN_VERIFICATION_STATUSES:
                    issues.append(
                        {
                            "severity": disc_sev,
                            "file": "metadata.json",
                            "message": (
                                f"invalid ai_assistance_disclosure.human_verification_status='{hvs}' "
                                f"(allowed: {sorted(HUMAN_VERIFICATION_STATUSES)})"
                            ),
                        }
                    )
                stages = disc.get("assisted_stages")
                if not isinstance(stages, list) or not stages:
                    issues.append(
                        {
                            "severity": disc_sev,
                            "file": "metadata.json",
                            "message": "ai_assistance_disclosure.assisted_stages must be a non-empty list",
                        }
                    )
        if draft_path.exists() and draft_read_error is None and draft_has_content:
            if not has_ai_disclosure_in_draft(prose_body, draft_headings):
                issues.append(
                    {
                        "severity": disc_sev,
                        "file": "review_draft.md",
                        "message": (
                            "review_draft.md prose lacks an AI assistance and human verification disclosure "
                            "statement (Cochrane RAISE 2026 / PRISMA-AI)"
                        ),
                    }
                )

    # 13. Citation verification report cross-gate (flag unresolved hard failures on kept records)
    cit_rep_path = project / "citation_verification_report.json"
    if cit_rep_path.is_file():
        try:
            cit_rep = json.loads(cit_rep_path.read_text(encoding="utf-8"))
            if isinstance(cit_rep, dict):
                cit_records = cit_rep.get("records")
                if isinstance(cit_records, list) and cit_records:
                    bad_kept = [
                        f"{r.get('record_id')}:{r.get('status')}"
                        for r in cit_records
                        if isinstance(r, dict)
                        and str(r.get("record_id") or "").strip() in keep_ids
                        and str(r.get("status") or "").strip() in {"retracted", "title_mismatch_chimera", "not_found"}
                    ]
                    if bad_kept:
                        issues.append(
                            {
                                "severity": "error",
                                "file": "citation_verification_report.json",
                                "message": (
                                    f"citation verification report contains unresolved hard failures on kept records: {bad_kept}"
                                ),
                            }
                        )
                    handle_only_kept = [
                        str(r.get("record_id") or "").strip()
                        for r in cit_records
                        if isinstance(r, dict)
                        and str(r.get("record_id") or "").strip() in keep_ids
                        and str(r.get("status") or "").strip() == "handle_resolved_title_unverified"
                    ]
                    if handle_only_kept:
                        issues.append(
                            {
                                "severity": "warning",
                                "file": "citation_verification_report.json",
                                "message": (
                                    "citation verification report has handle-resolved records whose landing-page title "
                                    f"was not machine-readable (spot-check manually): {handle_only_kept}"
                                ),
                            }
                        )
                elif isinstance(cit_rep.get("summary"), dict):
                    csum = cit_rep["summary"]
                    hard_counts = {
                        k: int(csum.get(k) or 0)
                        for k in ("retracted", "title_mismatch_chimera", "not_found")
                        if int(csum.get(k) or 0) > 0
                    }
                    if hard_counts:
                        issues.append(
                            {
                                "severity": "error",
                                "file": "citation_verification_report.json",
                                "message": (
                                    f"citation verification report reports unresolved hard failures: {hard_counts}"
                                ),
                            }
                        )
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            issues.append(
                {
                    "severity": "warning",
                    "file": "citation_verification_report.json",
                    "message": f"cannot parse citation_verification_report.json: {exc}",
                }
            )

    # 14. Numeric grounding report cross-gate (flag ungrounded quantitative claims as warnings)
    num_rep_path = project / "numeric_grounding_report.json"
    if num_rep_path.is_file():
        try:
            num_rep = json.loads(num_rep_path.read_text(encoding="utf-8"))
            if isinstance(num_rep, dict):
                findings = num_rep.get("ungrounded_findings")
                if isinstance(findings, list):
                    relevant_findings = [
                        f
                        for f in findings
                        if isinstance(f, dict)
                        and (
                            not f.get("record_ids")
                            or any(str(rid).strip() in keep_ids for rid in (f.get("record_ids") or []))
                        )
                    ]
                    if relevant_findings:
                        preview = "; ".join(
                            f"{f.get('location')}: '{f.get('raw_token')}'"
                            for f in relevant_findings[:5]
                        )
                        issues.append(
                            {
                                "severity": "warning",
                                "file": "numeric_grounding_report.json",
                                "message": (
                                    f"numeric grounding report flagged {len(relevant_findings)} ungrounded number(s) "
                                    f"on kept records (verify against _fulltext_cache/*.full.md): {preview}"
                                ),
                            }
                        )
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            issues.append(
                {
                    "severity": "warning",
                    "file": "numeric_grounding_report.json",
                    "message": f"cannot parse numeric_grounding_report.json: {exc}",
                }
            )

    # 15. Optional datapackage.json integrity verification (validates JSON & bus version when present)
    dp_path = project / "datapackage.json"
    dp_present = dp_path.is_file()
    if dp_present:
        try:
            dp_obj = json.loads(dp_path.read_text(encoding="utf-8"))
            if not isinstance(dp_obj, dict) or not isinstance(dp_obj.get("resources"), list):
                issues.append(
                    {
                        "severity": "error",
                        "file": "datapackage.json",
                        "message": "datapackage.json is malformed (missing 'resources' list)",
                    }
                )
            elif str(dp_obj.get("bus_schema_version") or "") != "3.0":
                issues.append(
                    {
                        "severity": "warning",
                        "file": "datapackage.json",
                        "message": f"unexpected bus_schema_version='{dp_obj.get('bus_schema_version')}' (expected '3.0')",
                    }
                )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            issues.append({"severity": "error", "file": "datapackage.json", "message": f"cannot parse JSON: {exc}"})

    if not args.blind_audit and metadata_path.exists() and isinstance(metadata, dict) and isinstance(metadata.get("ai_assistance_disclosure"), dict):
        record_verification_tool(metadata_path, "review_lint.py")

    errors = sum(1 for issue in issues if issue["severity"] == "error")
    warnings = sum(1 for issue in issues if issue["severity"] == "warning")
    report: dict[str, object] = {
        "project_dir": str(project),
        "audit_mode": "blind_audit" if args.blind_audit else "standard",
        "status": "pass" if errors == 0 else "fail",
        "summary": {"errors": errors, "warnings": warnings},
        "checks": {
            "screening_rows": len(screening),
            "evidence_rows": len(evidence),
            "reference_rows": len(reference_map),
            "claim_rows": len(claims),
            "route_rows": len(routes),
            "conflict_rows": len(conflicts),
            "coverage_audit_rows": len(coverage_audit),
            "required_files": len(REQUIRED_FILES),
            "datapackage_present": dp_present,
        },
        "issues": issues,
    }
    if args.blind_audit:
        artifact_hashes: dict[str, str] = {}
        for fname in (*CSV_SCHEMAS.keys(), "metadata.json", "review_draft.md", "datapackage.json"):
            fpath = project / fname
            if fpath.is_file():
                artifact_hashes[fname] = sha256_file(fpath)
        report["artifact_hashes"] = artifact_hashes
        report["blind_audit_findings"] = [
            {
                "severity": item["severity"],
                "file": item["file"],
                "finding": item["message"].split(" (")[0].strip(),
            }
            for item in issues
        ]

    report_path = Path(args.output).expanduser().resolve() if args.output else project / "review_lint_report.json"
    atomic_write_json(
        report_path,
        report,
        project_dir=project if report_path.parent == project else None,
        caller="review_lint.py",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
