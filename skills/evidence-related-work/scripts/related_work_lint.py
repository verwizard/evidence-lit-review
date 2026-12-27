#!/usr/bin/env python3
"""Five-layer deterministic & anti-strawman linter for evidence-related-work (supports --scan-unused-only & --blind-audit)."""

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

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_json,
    read_csv_rows,
    read_text_with_fallback,
    sha256_file,
)
from evidence_core.bibtex_utils import parse_bibtex_entries  # noqa: E402
from evidence_core.bus_schema import (  # noqa: E402
    HUMAN_VERIFICATION_STATUSES,
    record_verification_tool,
    verify_bus_compatibility,
)
from evidence_core.gate_lock import GateError, VerifiedBusSnapshot, verify_upstream_gates  # noqa: E402
from evidence_core.numeric_grounding import (  # noqa: E402
    FENCED_CODE_RE,
    REF_HEADING_RE,
    SENTENCE_SPLIT_RE,
    clean_latex_prose_for_grounding,
    load_cache_index,
    parse_latex_cite_keys,
    parse_refs_from_text,
    strip_latex_comments,
    verify_text_candidates,
)
from evidence_core.scholarly_api import tokenize_concepts  # noqa: E402

POSITIONING_REQUIRED_COLS = [
    "axis_id",
    "axis_title",
    "cars_move",
    "target_refs",
    "record_ids",
    "shared_strength",
    "structural_limitation_or_niche",
    "evidence_locators",
    "our_contrastive_wedge",
    "unused_chunk_check",
    "acknowledged_boundary",
]
ALLOWED_CARS_MOVES = {"move1_territory", "move2_niche", "move3_occupy"}
ALLOWED_UNUSED_CHECKS = {"pending", "clear", "verified_bounded", "unacknowledged_contradiction_risk"}
ALLOWED_GRAPH_ROLES = {"premise", "limitation", "wedge", "contribution"}
ALLOWED_INFERENCE_TYPES = {"deduction", "abduction", "induction"}

FULLTEXT_LOCATOR_RE = re.compile(
    r"\bpp?\.?\s*\d|\bpages?\s*\d|\bsec(?:tion)?s?\b|\btables?\b|\bfigs?\b|\bfigures?\b"
    r"|\beq(?:uation)?s?\b|\bappendix\b|\bapp\.?\b|\bchap(?:ter)?s?\b|§"
    r"|第\s*[0-9一二三四五六七八九十]+\s*[节章页]|表\s*\d|图\s*\d|附录",
    re.IGNORECASE,
)
ABSTRACT_ONLY_RE = re.compile(r"^\s*(?:abstract|摘要|metadata|title)\s*$", re.IGNORECASE)
BACKTICK_REF_RE = re.compile(r"`\[(\d+)\]`")
PLACEHOLDER_RESIDUE_RE = re.compile(
    r"<RECORD_[A-Z0-9_]+>|【待补充】|\[请填写\]|\bTBD\b|\bTODO\b|待核实|待补充|此处建议配图|（仅作示例）|（模拟数据）",
    re.IGNORECASE,
)
AI_DISCLOSURE_RE = re.compile(
    r"Cochrane[\s\-]+RAISE|PRISMA-AI|human_verification_status|人工复核|AI\s*辅助",
    re.IGNORECASE,
)
# Defensive / ablation / limitation / appendix sections where uncited counter-evidence often lives
HIGH_RISK_SECTION_RE = re.compile(
    r"limitation|discussion|ablation|appendix|failure|mitigat|robustness|recalibrat|"
    r"error\s+analysis|sensitivity|trade[\-\s]?off|discrepancy|boundary|"
    r"局限|讨论|消融|附录|误差分析|失败分析|鲁棒|重校准|敏感性",
    re.IGNORECASE,
)
MITIGATION_CUE_RE = re.compile(
    r"\b(?:address(?:es|ed|ing)?|mitigat(?:es|ed|ing)?|evaluat(?:es|ed|ing)?|ablat(?:es|ed|ing|ion)?|"
    r"propos(?:es|ed|ing)?|handl(?:es|ed|ing)?|improv(?:es|ed|ing)?|recalibrat(?:es|ed|ing|ion)?|"
    r"refin(?:es|ed|ing|ement)?|analyz(?:es|ed|ing)?|discuss(?:es|ed|ing)?|demonstrat(?:es|ed|ing)?|"
    r"resolv(?:es|ed|ing)?|introduc(?:es|ed|ing)?|prevent(?:s|ed|ing)?|reduc(?:es|ed|ing)?|explicitly)\b"
    r"|缓解|处理|分析|消融|实验|改进|讨论|校准|解决|抑制|降低|显式|引入",
    re.IGNORECASE,
)
CRITIQUE_NEG_NOISE_RE = re.compile(
    r"\b(?:fails?\s+to|lacks?|ignores?|omits?|does\s+not|do\s+not|cannot|never|without|no\s+explicit|"
    r"remains?\s+undisclosed|untested|missing|overlooks?)\b|未能|缺少|缺乏|忽略|未披露|未验证|没有",
    re.IGNORECASE,
)
# Anti-laundry-list single-paper lead sentence detectors
EN_LAUNDRY_SENT_RE = re.compile(
    r"^\s*(?:[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?|[A-Z][A-Za-z0-9\-]+)\s*(?:\(\d{4}\))?\s*"
    r"\\(?:cite|citet|citep|textcite)\*?(?:\[[^\]]*\])*\{([^,}]+)\}\s+"
    r"(?:propos|introduc|present|develop|design|us|employ|adopt|train|evaluat|show|demonstrat|report|appli|extend)",
    re.IGNORECASE,
)
ZH_LAUNDRY_SENT_RE = re.compile(
    r"^\s*(?:[\u4e00-\u9fffA-Za-z0-9\-]{2,20}(?:等|等人)?)\s*\[\d+\]\s*"
    r"(?:提出|设计|采用|引入|构建|使用|基于|利用|通过|探索|报告|验证|展示)",
)
MOVE3_CONTRAST_RE = re.compile(
    r"\b(?:in\s+contrast|unlike|different\s+from|whereas|by\s+contrast|conversely|rather\s+than|"
    r"our\s+(?:method|approach|framework|work|protocol|study|blueprint|selection)|this\s+(?:work|study|paper)|we\s+(?:instead|focus|depart|bridge|enforce|target))\b"
    r"|相比之下|不同于|与之不同|针对上述|针对这一|本课题|本文(?:方法|工作|研究|方案|聚焦|面向|提出|不同于)",
    re.IGNORECASE,
)
GBT_CARRIER_RE = re.compile(r"\[(?:J|C|M|D|PP|DS|EB|R|S|P|N|A|CM)(?:/OL)?\]")


def _cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def _parse_cached_sections(cache_path: Path) -> list[tuple[str, str]]:
    """Split a cached .full.md or .md card into (section_heading, body_text) tuples."""
    text = read_text_with_fallback(cache_path)
    # Drop front metadata block before first ## heading
    parts = re.split(r"(?m)^(#{2,3}\s+.+)$", text)
    sections: list[tuple[str, str]] = []
    if len(parts) < 3:
        return [("Full Text", text)]
    for idx in range(1, len(parts), 2):
        heading = parts[idx].lstrip("#").strip()
        body = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
        if heading.lower() in {"metadata", "outline", "table of contents", "figures"}:
            continue
        if re.match(r"^(?:table|fig(?:ure)?)\s*\d+\s*:", heading, re.IGNORECASE):
            continue
        if body:
            sections.append((heading, body))
    return sections


def _extract_cited_section_tokens(locators: str) -> set[str]:
    """Extract normalized section/table identifiers (including simple ranges like 5-9 or 4.3-4.6) from evidence_locators."""
    tokens: set[str] = set()
    text = locators or ""
    for m in re.finditer(
        r"\b(?:sec(?:tion)?s?\.?|app(?:endix)?\.?|tab(?:le)?s?\.?|fig(?:ure)?s?\.?)\s*"
        r"([A-Z]\.?\d+|\d+(?:\.\d+)*)(?:\s*[–—\-]\s*([A-Z]\.?\d+|\d+(?:\.\d+)*))?",
        text,
        re.IGNORECASE,
    ):
        a = m.group(1).lower().rstrip(".")
        b = (m.group(2) or "").lower().rstrip(".")
        tokens.add(a)
        if b:
            tokens.add(b)
            if a.isdigit() and b.isdigit() and int(a) <= int(b) <= int(a) + 12:
                for n in range(int(a), int(b) + 1):
                    tokens.add(str(n))
            elif "." in a and "." in b and a.split(".")[0] == b.split(".")[0]:
                pref, sa = a.split(".", 1)
                _, sb = b.split(".", 1)
                if sa.isdigit() and sb.isdigit() and int(sa) <= int(sb) <= int(sa) + 10:
                    for n in range(int(sa), int(sb) + 1):
                        tokens.add(f"{pref}.{n}")
    for m in re.finditer(r"(?:附录|第)\s*([A-Z]?\d+(?:\.\d+)*)", text):
        tokens.add(m.group(1).lower())
    if re.search(r"\blimitation", text, re.IGNORECASE) or "局限" in text:
        tokens.add("limitations")
    if re.search(r"\bablation", text, re.IGNORECASE) or "消融" in text:
        tokens.add("ablation")
    return tokens


def _heading_is_cited(heading: str, cited_tokens: set[str]) -> bool:
    h_low = heading.lower()
    if "limitations" in cited_tokens and ("limitation" in h_low or "局限" in h_low):
        return True
    if "ablation" in cited_tokens and ("ablation" in h_low or "消融" in h_low):
        return True
    for tok in cited_tokens:
        if len(tok) >= 2 and re.search(rf"(?<![a-z0-9.]){re.escape(tok)}(?![a-z0-9.])", h_low):
            return True
    return False


def run_unused_chunk_scan(
    project: Path,
    pos_rows: list[dict[str, str]],
    *,
    cache_dir: Path | None = None,
) -> dict[str, object]:
    """Scan uncited sections in _fulltext_cache/*.full.md to detect cherry-picked strawman critiques."""
    cdir = cache_dir if cache_dir is not None else (project / "_fulltext_cache")
    findings: list[dict[str, object]] = []
    scanned_pairs = 0
    caches_missing = 0

    for row in pos_rows:
        axis_id = _cell(row, "axis_id") or "?"
        critique = _cell(row, "structural_limitation_or_niche")
        if not critique or len(critique) < 12:
            continue
        rids = [tok.strip() for tok in re.split(r"[;,|\s]+", _cell(row, "record_ids")) if re.fullmatch(r"R\d{1,4}", tok.strip())]
        locators = _cell(row, "evidence_locators")
        cited_tokens = _extract_cited_section_tokens(locators)
        critique_clean = CRITIQUE_NEG_NOISE_RE.sub(" ", critique)
        critique_terms = tokenize_concepts(critique_clean)
        if len(critique_terms) < 2:
            continue

        check_status = _cell(row, "unused_chunk_check").lower()
        ack_bound = _cell(row, "acknowledged_boundary")
        is_bounded = (check_status == "verified_bounded") and (len(ack_bound) >= 10)

        for rid in rids:
            full_p = cdir / f"{rid}.full.md"
            card_p = cdir / f"{rid}.md"
            target_p = full_p if full_p.is_file() else (card_p if card_p.is_file() else None)
            if target_p is None:
                caches_missing += 1
                continue
            scanned_pairs += 1
            sections = _parse_cached_sections(target_p)
            for sec_heading, sec_body in sections:
                if _heading_is_cited(sec_heading, cited_tokens):
                    continue
                if not HIGH_RISK_SECTION_RE.search(sec_heading):
                    continue
                sec_terms = tokenize_concepts(f"{sec_heading} {sec_body[:6000]}")
                heading_terms = tokenize_concepts(sec_heading)
                shared = sorted(critique_terms & sec_terms)
                heading_shared = sorted(critique_terms & heading_terms)
                overlap = len(shared) / float(max(1, min(8, len(critique_terms))))
                heading_overlap = len(heading_shared) / float(max(1, min(4, len(heading_terms)))) if heading_terms else 0.0
                has_mitigation = bool(MITIGATION_CUE_RE.search(sec_body[:4000]) or MITIGATION_CUE_RE.search(sec_heading))

                if has_mitigation and ((overlap >= 0.45 and len(shared) >= 3) or (heading_overlap >= 0.50 and len(heading_shared) >= 2 and len(shared) >= 3)):
                    snip = re.sub(r"\s+", " ", sec_body[:220]).strip()
                    findings.append(
                        {
                            "axis_id": axis_id,
                            "record_id": rid,
                            "cache_file": target_p.name,
                            "cited_locators": locators,
                            "uncited_section_heading": sec_heading,
                            "concept_overlap": round(min(1.0, overlap), 3),
                            "matched_concepts": shared[:8],
                            "snippet": snip,
                            "resolution_status": "resolved_bounded" if is_bounded else "unacknowledged_contradiction_risk",
                            "acknowledged_boundary": ack_bound if is_bounded else "",
                        }
                    )

    unack_count = sum(1 for f in findings if f["resolution_status"] == "unacknowledged_contradiction_risk")
    return {
        "project_dir": str(project),
        "cache_dir": str(cdir),
        "status": "pass" if unack_count == 0 else "warning",
        "summary": {
            "rows_evaluated": len(pos_rows),
            "record_cache_pairs_scanned": scanned_pairs,
            "caches_missing": caches_missing,
            "total_flagged_uncited_sections": len(findings),
            "resolved_bounded": len(findings) - unack_count,
            "unacknowledged_contradiction_risks": unack_count,
        },
        "findings": findings,
    }


def _strip_heading_lines(text: str, *, is_latex: bool) -> str:
    """Turn standalone section/label heading lines into paragraph breaks so following prose is never skipped."""
    out: list[str] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if is_latex and re.match(r"^\\(?:section|subsection|subsubsection|label|paragraph)\*?\s*\{[^}]*\}\s*$", s):
            out.append("")
        elif not is_latex and s.startswith("#"):
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def _split_prose_sentences(para: str) -> list[str]:
    """Split prose into sentences without breaking on 'et al.', 'Sec.', 'Fig.', 'vs.', etc."""
    protected = re.sub(
        r"\b(et\s+al|Sec|Secs|Tab|Tabs|Fig|Figs|Eq|Eqs|App|pp|vs|e\.g|i\.e)\.",
        r"\1<DOT>",
        para,
        flags=re.IGNORECASE,
    )
    return [s.replace("<DOT>", ".").strip() for s in SENTENCE_SPLIT_RE.split(protected) if s.strip()]


def _check_laundry_list_paragraphs(text: str, *, is_latex: bool) -> list[str]:
    """Detect paragraphs with >=3 consecutive single-paper lead sentences."""
    warnings: list[str] = []
    cleaned = strip_latex_comments(text) if is_latex else FENCED_CODE_RE.sub("", text)
    if not is_latex:
        ref_cut = REF_HEADING_RE.search(cleaned)
        if ref_cut:
            cleaned = cleaned[: ref_cut.start()]
    cleaned = _strip_heading_lines(cleaned, is_latex=is_latex)
    pat = EN_LAUNDRY_SENT_RE if is_latex else ZH_LAUNDRY_SENT_RE

    for p_idx, para in enumerate(re.split(r"\n\s*\n", cleaned), start=1):
        p = para.strip()
        if not p or p.startswith(("#", "|", "\\begin", ">")):
            continue
        sents = _split_prose_sentences(p)
        streak = 0
        max_streak = 0
        for s in sents:
            if pat.search(s):
                streak += 1
                max_streak = max(max_streak, streak)
            else:
                streak = 0
        if max_streak >= 3:
            warnings.append(f"Paragraph {p_idx} has {max_streak} consecutive single-paper lead sentences (laundry-list pattern)")
    return warnings


def _strip_trailing_tables(body: str, *, is_latex: bool) -> str:
    """Strip trailing comparative table blocks so Move-3 checks inspect closing prose."""
    if is_latex:
        cleaned = re.sub(r"\\begin\{table\*?\}[\s\S]*?\\end\{table\*?\}\s*$", "", body.strip())
        return cleaned.strip() or body.strip()
    lines = body.strip().splitlines()
    while lines and (not lines[-1].strip() or lines[-1].strip().startswith("|")):
        lines.pop()
    stripped = "\n".join(lines).strip()
    return stripped or body.strip()


def _check_move3_subsection_closures(text: str, *, is_latex: bool) -> list[str]:
    """Ensure every thematic subsection ends with a Move-3 contrastive wedge."""
    missing: list[str] = []
    if is_latex:
        cleaned = strip_latex_comments(text)
        parts = re.split(r"(?m)^(\\subsection\*?\{[^}]+\})", cleaned)
        for idx in range(1, len(parts), 2):
            heading = parts[idx]
            body = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
            if not body:
                continue
            prose_body = _strip_trailing_tables(body, is_latex=True)
            tail = prose_body[-600:]
            if not MOVE3_CONTRAST_RE.search(tail):
                missing.append(heading)
    else:
        ref_cut = REF_HEADING_RE.search(text)
        body_all = text[: ref_cut.start()] if ref_cut else text
        parts = re.split(r"(?m)^(###\s+.+)$", body_all)
        for idx in range(1, len(parts), 2):
            heading = parts[idx].strip()
            if re.search(r"AI\s*辅助|声明|披露|小结|总结|综述|disclosure", heading, re.IGNORECASE):
                continue
            body = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
            if not body:
                continue
            prose_body = _strip_trailing_tables(body, is_latex=False)
            tail = prose_body[-500:]
            if not MOVE3_CONTRAST_RE.search(tail):
                missing.append(heading)
    return missing


def _verify_prose_numbers(
    text: str,
    *,
    is_latex: bool,
    surface: str,
    key_to_rid: dict[str, str],
    ref_to_rid: dict[int, str],
    index_by_rid: dict[str, object],
) -> tuple[int, int, list[dict[str, object]]]:
    """Run Layer-5 4-tier numeric grounding on empirical sentences in .tex or .md."""
    tier_counts = {"exact": 0, "scaled_percent": 0, "rounded": 0, "derived_delta_or_ratio": 0}
    ungrounded: list[dict[str, object]] = []
    total_chk = 0
    total_grd = 0

    if is_latex:
        body = _strip_heading_lines(strip_latex_comments(text), is_latex=True)
    else:
        ref_cut = REF_HEADING_RE.search(text)
        body = _strip_heading_lines(FENCED_CODE_RE.sub("", text[: ref_cut.start()] if ref_cut else text), is_latex=False)

    for p_idx, para in enumerate(re.split(r"\n\s*\n", body), start=1):
        p = para.strip()
        if not p or p.startswith(("#", "|", "\\begin", ">")):
            continue
        if is_latex:
            para_rids = sorted({key_to_rid[k] for k in parse_latex_cite_keys(p) if k in key_to_rid})
        else:
            para_rids = sorted({ref_to_rid[n] for n in parse_refs_from_text(p) if n in ref_to_rid})
        if not para_rids:
            continue
        for s_idx, sent in enumerate(_split_prose_sentences(p), start=1):
            sent = sent.strip()
            if not sent:
                continue
            if is_latex:
                sent_rids = sorted({key_to_rid[k] for k in parse_latex_cite_keys(sent) if k in key_to_rid})
                clean_s = clean_latex_prose_for_grounding(sent)
            else:
                sent_rids = sorted({ref_to_rid[n] for n in parse_refs_from_text(sent) if n in ref_to_rid})
                clean_s = sent
            if not sent_rids:
                continue
            use_rids = sorted(set(sent_rids) | set(para_rids))
            if any(index_by_rid.get(r) is None for r in use_rids):
                if any(index_by_rid.get(r) is None for r in sent_rids):
                    continue
                use_rids = sent_rids
            indices = [index_by_rid[r] for r in use_rids if index_by_rid.get(r) is not None]
            if not indices:
                continue
            chk, grd = verify_text_candidates(
                clean_s,
                indices,  # type: ignore[arg-type]
                surface=surface,
                location=f"para {p_idx}, sent {s_idx}",
                record_ids=sent_rids,
                tier_counts=tier_counts,
                ungrounded_out=ungrounded,
            )
            total_chk += chk
            total_grd += grd
    return total_chk, total_grd, ungrounded


def _sanitize_blind_msg(msg: str) -> str:
    return re.sub(r"\(allowed:\s*\[[^\]]+\]\)", "(outside controlled vocabulary)", msg)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument(
        "--mode",
        choices=("auto", "latex-paper", "zh-thesis", "both"),
        default="auto",
        help="Deliverable genre mode to validate (default: auto from rw_metadata.json)",
    )
    parser.add_argument(
        "--gbt-profile",
        choices=("2025", "2015"),
        default="2025",
        help="GB/T 7714 bibliography compliance profile for Chinese mode (default: 2025)",
    )
    parser.add_argument(
        "--scan-unused-only",
        action="store_true",
        help="Run pre-gate Unused-Chunk Anti-Strawman Scan on positioning_matrix.csv and exit",
    )
    parser.add_argument("--strict", action="store_true", help="Upgrade anti-strawman, grounding, and disclosure warnings to errors")
    parser.add_argument("--blind-audit", action="store_true", help="Run read-only blank-context audit with SHA-256 manifest")
    parser.add_argument("--output", help="Optional JSON report path")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    rw_dir = project / "related_work"

    # Pre-gate standalone Unused-Chunk Anti-Strawman Scan mode
    if args.scan_unused_only:
        pos_path = rw_dir / "positioning_matrix.csv"
        if not pos_path.is_file():
            print(json.dumps({"status": "error", "error": f"Missing {pos_path}"}, ensure_ascii=False, indent=2))
            return 1
        scan_rep = run_unused_chunk_scan(project, read_csv_rows(pos_path))
        out_p = Path(args.output).expanduser().resolve() if args.output else (rw_dir / "unused_chunk_scan_report.json")
        atomic_write_json(out_p, scan_rep, project_dir=project, caller="related_work_lint.py:scan_unused")
        record_verification_tool(rw_dir / "rw_metadata.json", "related_work_lint.py:scan_unused")
        print(json.dumps(scan_rep, ensure_ascii=False, indent=2))
        if args.strict and scan_rep["summary"]["unacknowledged_contradiction_risks"] > 0:
            return 1
        return 0

    issues: list[dict[str, str]] = []

    def add_issue(severity: str, file_rel: str, message: str) -> None:
        issues.append({"severity": severity, "file": file_rel, "message": message})

    ok_bus, bus_errs = verify_bus_compatibility(project)
    for err in bus_errs:
        add_issue("error", "datapackage.json", err)

    # Layer 5a: Cryptographic HITL outline lock & zero-TOCTOU snapshot
    approval_path = rw_dir / "gates" / "rw_outline.approval.json"
    snap: VerifiedBusSnapshot | None = None
    try:
        snap = verify_upstream_gates(project, approval_path, expected_gate_id="rw_outline")
    except GateError as exc:
        add_issue("error", "related_work/gates/rw_outline.approval.json", str(exc))

    rw_meta: dict[str, object] = {}
    rw_meta_path = rw_dir / "rw_metadata.json"
    if not rw_meta_path.is_file():
        add_issue("error", "related_work/rw_metadata.json", "Missing required rw_metadata.json")
    else:
        try:
            rw_meta = json.loads(rw_meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            add_issue("error", "related_work/rw_metadata.json", f"Invalid JSON: {exc}")

    mode = args.mode if args.mode != "auto" else str(rw_meta.get("mode") or "both")
    if mode not in {"latex-paper", "zh-thesis", "both"}:
        mode = "both"

    # Load verified upstream tables from snapshot (zero TOCTOU) or fallback disk
    ref_map = snap.read_csv("reference_map.csv") if (snap and snap.has_file("reference_map.csv")) else read_csv_rows(project / "reference_map.csv")
    bibliometrics = snap.read_csv("bibliometrics.csv") if (snap and snap.has_file("bibliometrics.csv")) else read_csv_rows(project / "bibliometrics.csv")
    evidence = snap.read_csv("evidence_table.csv") if (snap and snap.has_file("evidence_table.csv")) else read_csv_rows(project / "evidence_table.csv")

    valid_ref_nos = {_cell(r, "ref_no") for r in ref_map if _cell(r, "ref_no")}
    valid_ref_ints: set[int] = set()
    ref_to_rid: dict[int, str] = {}
    key_to_rid: dict[str, str] = {}
    valid_rids: set[str] = set()
    for r in ref_map:
        rid = _cell(r, "record_id")
        if rid:
            valid_rids.add(rid)
        ck = _cell(r, "cite_key")
        if ck and rid:
            key_to_rid[ck] = rid
        m = re.fullmatch(r"\[(\d+)\]", _cell(r, "ref_no"))
        if m:
            num = int(m.group(1))
            valid_ref_ints.add(num)
            if rid:
                ref_to_rid[num] = rid

    # Retraction / failed citation records from citation_verification_report.json
    bad_citation_rids: dict[str, str] = {}
    cit_rep_path = project / "citation_verification_report.json"
    if cit_rep_path.is_file():
        try:
            cit_rep = json.loads(cit_rep_path.read_text(encoding="utf-8"))
            for rec in cit_rep.get("records") or []:
                if not isinstance(rec, dict):
                    continue
                rid = str(rec.get("record_id") or "").strip()
                st = str(rec.get("status") or "").strip()
                if rid and (rec.get("is_retracted") or st in {"retracted", "title_mismatch_chimera", "not_found"}):
                    bad_citation_rids[rid] = "retracted" if rec.get("is_retracted") else st
        except (OSError, json.JSONDecodeError):
            pass

    # Validate reasoning_graph.json
    graph: dict[str, object] = {}
    if snap and snap.has_file("related_work/reasoning_graph.json"):
        graph = snap.read_json("related_work/reasoning_graph.json")
    elif (rw_dir / "reasoning_graph.json").is_file():
        try:
            graph = json.loads((rw_dir / "reasoning_graph.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            add_issue("error", "related_work/reasoning_graph.json", f"Invalid JSON: {exc}")
    else:
        add_issue("error", "related_work/reasoning_graph.json", "Missing reasoning_graph.json")

    if graph:
        nodes = graph.get("nodes") or []
        edges = graph.get("edges") or []
        subs = graph.get("subsection_plan") or []
        if not isinstance(nodes, list) or len(nodes) < 3:
            add_issue("error", "related_work/reasoning_graph.json", "reasoning_graph.json must define >= 3 logical nodes")
        node_ids: set[str] = set()
        for n in (nodes if isinstance(nodes, list) else []):
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or "").strip()
            role = str(n.get("role") or "").strip()
            if nid:
                node_ids.add(nid)
            if role not in ALLOWED_GRAPH_ROLES:
                add_issue("error", "related_work/reasoning_graph.json", f"Node '{nid}' has invalid role='{role}' (allowed: {sorted(ALLOWED_GRAPH_ROLES)})")
        for e in (edges if isinstance(edges, list) else []):
            if not isinstance(e, dict):
                continue
            src, dst = str(e.get("source") or ""), str(e.get("target") or "")
            itype = str(e.get("inference_type") or "")
            if src not in node_ids or dst not in node_ids:
                add_issue("error", "related_work/reasoning_graph.json", f"Edge ({src} -> {dst}) references unknown node id")
            if itype not in ALLOWED_INFERENCE_TYPES:
                add_issue("error", "related_work/reasoning_graph.json", f"Edge ({src} -> {dst}) has invalid inference_type='{itype}' (allowed: {sorted(ALLOWED_INFERENCE_TYPES)})")
        if not isinstance(subs, list) or len(subs) < 2:
            add_issue("error", "related_work/reasoning_graph.json", "subsection_plan must define >= 2 thematic axes")

    # Validate positioning_matrix.csv + Layer 2 Unused-Chunk Anti-Strawman Scan
    pos_rows: list[dict[str, str]] = []
    if snap and snap.has_file("related_work/positioning_matrix.csv"):
        pos_rows = snap.read_csv("related_work/positioning_matrix.csv")
    elif (rw_dir / "positioning_matrix.csv").is_file():
        pos_rows = read_csv_rows(rw_dir / "positioning_matrix.csv")
    else:
        add_issue("error", "related_work/positioning_matrix.csv", "Missing positioning_matrix.csv")

    if len(pos_rows) < 2:
        add_issue("error", "related_work/positioning_matrix.csv", f"Expected >= 2 positioning rows, found {len(pos_rows)}")
    elif pos_rows:
        missing_cols = [c for c in POSITIONING_REQUIRED_COLS if c not in pos_rows[0]]
        if missing_cols:
            add_issue("error", "related_work/positioning_matrix.csv", f"Missing required columns: {missing_cols}")

    for idx, row in enumerate(pos_rows, start=1):
        aid = _cell(row, "axis_id") or f"row_{idx}"
        if None in row and row[None]:
            add_issue("error", "related_work/positioning_matrix.csv", f"{aid} has unquoted commas causing overflow columns: {row[None]}")
        cm = _cell(row, "cars_move")
        if cm not in ALLOWED_CARS_MOVES:
            add_issue("error", "related_work/positioning_matrix.csv", f"{aid} has invalid cars_move='{cm}' (allowed: {sorted(ALLOWED_CARS_MOVES)})")
        uc = _cell(row, "unused_chunk_check")
        if uc not in ALLOWED_UNUSED_CHECKS:
            add_issue("error", "related_work/positioning_matrix.csv", f"{aid} has invalid unused_chunk_check='{uc}' (allowed: {sorted(ALLOWED_UNUSED_CHECKS)})")
        loc = _cell(row, "evidence_locators")
        if not loc or ABSTRACT_ONLY_RE.match(loc) or not FULLTEXT_LOCATOR_RE.search(loc):
            add_issue("error", "related_work/positioning_matrix.csv", f"{aid} lacks concrete full-text section/page/table locator: '{loc}'")
        for rnum in parse_refs_from_text(_cell(row, "target_refs")):
            if rnum not in valid_ref_ints:
                add_issue("error", "related_work/positioning_matrix.csv", f"{aid} cites unknown upstream ref [{rnum}]")
        for rid in re.findall(r"\bR\d{1,4}\b", _cell(row, "record_ids")):
            if rid not in valid_rids:
                add_issue("error", "related_work/positioning_matrix.csv", f"{aid} references unknown upstream record_id '{rid}'")

    scan_rep = run_unused_chunk_scan(project, pos_rows)
    if not args.blind_audit:
        atomic_write_json(rw_dir / "unused_chunk_scan_report.json", scan_rep, project_dir=project, caller="related_work_lint.py")
    unack_findings = [f for f in scan_rep["findings"] if f["resolution_status"] == "unacknowledged_contradiction_risk"]
    for uf in unack_findings:
        sev = "error" if args.strict else "warning"
        add_issue(
            sev,
            "related_work/unused_chunk_scan_report.json",
            f"Anti-strawman risk on {uf['axis_id']} ({uf['record_id']}): uncited section '{uf['uncited_section_heading']}' "
            f"(overlap={uf['concept_overlap']}) may already address criticized limitation; cite locator or document scope in acknowledged_boundary.",
        )

    # Pre-load full-text cache indices for Layer-5 numeric grounding
    ev_by_rid = {_cell(r, "record_id"): r for r in evidence if _cell(r, "record_id")}
    index_by_rid: dict[str, object] = {}
    cdir = project / "_fulltext_cache"
    for rid in valid_rids:
        sidx = load_cache_index(cdir, rid)
        if sidx is not None and _cell(ev_by_rid.get(rid, {}), "evidence_strength") == "strong" and sidx.source_mode in {"arxiv_abstract", "doi_abstract"}:
            sidx = None
        index_by_rid[rid] = sidx

    disc_sev = "error" if args.strict else "warning"
    total_num_checked = 0
    total_num_grounded = 0
    all_ungrounded: list[dict[str, object]] = []
    all_cited_rids: set[str] = set()

    # Layer 1, 3, 4, 5: English LaTeX deliverable
    if mode in {"latex-paper", "both"}:
        tex_path = rw_dir / "related_work.tex"
        bib_path = rw_dir / "related_work.bib"
        if not tex_path.is_file():
            add_issue("error", "related_work/related_work.tex", f"Missing required deliverable for mode='{mode}'")
        if not bib_path.is_file():
            add_issue("error", "related_work/related_work.bib", f"Missing zero-orphan BibTeX subset for mode='{mode}' (run compile_bib_subset.py)")
        if tex_path.is_file():
            tex_raw = read_text_with_fallback(tex_path)
            if len(strip_latex_comments(tex_raw).strip()) < 400:
                add_issue("error", "related_work/related_work.tex", "LaTeX Related Work prose is too short (< 400 chars)")
            cited_keys = list(dict.fromkeys(parse_latex_cite_keys(tex_raw)))
            if len(cited_keys) < 2:
                add_issue("error", "related_work/related_work.tex", "related_work.tex must cite >= 2 verified upstream BibTeX keys")

            for k in cited_keys:
                if k not in key_to_rid:
                    add_issue("error", "related_work/related_work.tex", f"Cites unknown BibTeX key '{k}' not present in reference_map.csv")
                else:
                    rid = key_to_rid[k]
                    all_cited_rids.add(rid)
                    if rid in bad_citation_rids:
                        add_issue("error", "related_work/related_work.tex", f"Cites {bad_citation_rids[rid]} record '{k}' ({rid})")

            if bib_path.is_file():
                bib_entries = parse_bibtex_entries(read_text_with_fallback(bib_path))
                bib_keys = {str(e.get("_key") or "") for e in bib_entries if e.get("_key")}
                cited_set = set(cited_keys)
                missing_in_bib = sorted(cited_set - bib_keys)
                orphan_in_bib = sorted(bib_keys - cited_set)
                if missing_in_bib:
                    add_issue("error", "related_work/related_work.bib", f"Cited keys missing from related_work.bib: {missing_in_bib}")
                if orphan_in_bib:
                    add_issue("error", "related_work/related_work.bib", f"Orphan unused BibTeX entries in related_work.bib (zero-orphan rule): {orphan_in_bib}")

            # CiteAnchor abstention check in bib_compile_report.json
            bib_rep_p = rw_dir / "bib_compile_report.json"
            if bib_rep_p.is_file():
                try:
                    brep = json.loads(bib_rep_p.read_text(encoding="utf-8"))
                    if brep.get("abstention_items"):
                        add_issue("error", "related_work/bib_compile_report.json", f"Unresolved CiteAnchor abstention items present: {len(brep['abstention_items'])}")
                except (OSError, json.JSONDecodeError):
                    pass

            res_m = PLACEHOLDER_RESIDUE_RE.search(strip_latex_comments(tex_raw))
            if res_m:
                add_issue("error", "related_work/related_work.tex", f"Contains placeholder or AI residue: '{res_m.group(0)}'")

            for lw in _check_laundry_list_paragraphs(tex_raw, is_latex=True):
                add_issue("warning", "related_work/related_work.tex", lw)
            for mh in _check_move3_subsection_closures(tex_raw, is_latex=True):
                add_issue("error" if args.strict else "warning", "related_work/related_work.tex", f"Subsection '{mh}' lacks closing CARS Move-3 contrastive wedge")

            chk, grd, ung = _verify_prose_numbers(
                tex_raw, is_latex=True, surface="related_work.tex",
                key_to_rid=key_to_rid, ref_to_rid=ref_to_rid, index_by_rid=index_by_rid,
            )
            total_num_checked += chk
            total_num_grounded += grd
            all_ungrounded.extend(ung)

    # Layer 1, 3, 4, 5: Chinese thesis deliverable
    if mode in {"zh-thesis", "both"}:
        zh_path = rw_dir / "related_work_zh.md"
        if not zh_path.is_file():
            add_issue("error", "related_work/related_work_zh.md", f"Missing required deliverable for mode='{mode}'")
        else:
            zh_raw = read_text_with_fallback(zh_path)
            ref_cut = REF_HEADING_RE.search(zh_raw)
            zh_prose = FENCED_CODE_RE.sub("", zh_raw[: ref_cut.start()] if ref_cut else zh_raw)
            if len(zh_prose.strip()) < 400:
                add_issue("error", "related_work/related_work_zh.md", "Chinese thesis Related Work prose is too short (< 400 chars)")

            bt_hits = BACKTICK_REF_RE.findall(zh_prose)
            if bt_hits:
                add_issue("warning", "related_work/related_work_zh.md", f"Backtick-wrapped citation markers found (use plain [N]): {bt_hits[:5]}")

            cited_nums = parse_refs_from_text(zh_prose)
            if len(cited_nums & valid_ref_ints) < 2:
                add_issue("error", "related_work/related_work_zh.md", "related_work_zh.md must cite >= 2 verified upstream [N] references")
            for num in sorted(cited_nums):
                if num not in valid_ref_ints:
                    add_issue("error", "related_work/related_work_zh.md", f"Cites unknown upstream reference number [{num}]")
                elif num in ref_to_rid:
                    rid = ref_to_rid[num]
                    all_cited_rids.add(rid)
                    if rid in bad_citation_rids:
                        add_issue("error", "related_work/related_work_zh.md", f"Cites {bad_citation_rids[rid]} record [{num}] ({rid})")

            if not ref_cut:
                add_issue("error", "related_work/related_work_zh.md", "Missing `## 参考文献` section for GB/T 7714 compliance")
            else:
                ref_block = zh_raw[ref_cut.end() :]
                bib_nums = {int(m.group(1)) for m in re.finditer(r"(?m)^\[(\d+)\]\s+", ref_block)}
                missing_bib_nums = sorted((cited_nums & valid_ref_ints) - bib_nums)
                if missing_bib_nums:
                    add_issue("error", "related_work/related_work_zh.md", f"Inline cited references missing from `## 参考文献`: {missing_bib_nums}")
                if not GBT_CARRIER_RE.search(ref_block):
                    add_issue("error", "related_work/related_work_zh.md", f"`## 参考文献` lacks GB/T 7714-{args.gbt_profile} carrier tags ([J/OL], [C/OL], [PP/OL], etc.)")

            res_m = PLACEHOLDER_RESIDUE_RE.search(zh_prose)
            if res_m:
                add_issue("error", "related_work/related_work_zh.md", f"Contains placeholder or AI residue: '{res_m.group(0)}'")
            if not AI_DISCLOSURE_RE.search(zh_raw):
                add_issue(disc_sev, "related_work/related_work_zh.md", "Missing Cochrane RAISE 2026 / PRISMA-AI assistance disclosure")

            for lw in _check_laundry_list_paragraphs(zh_raw, is_latex=False):
                add_issue("warning", "related_work/related_work_zh.md", lw)
            for mh in _check_move3_subsection_closures(zh_raw, is_latex=False):
                add_issue("error" if args.strict else "warning", "related_work/related_work_zh.md", f"Subsection '{mh}' lacks closing CARS Move-3 contrastive wedge")

            chk, grd, ung = _verify_prose_numbers(
                zh_raw, is_latex=False, surface="related_work_zh.md",
                key_to_rid=key_to_rid, ref_to_rid=ref_to_rid, index_by_rid=index_by_rid,
            )
            total_num_checked += chk
            total_num_grounded += grd
            all_ungrounded.extend(ung)

    # Layer 5b: Numeric grounding findings
    for uf in all_ungrounded:
        add_issue(
            "error" if args.strict else "warning",
            f"related_work/{uf['surface']}",
            f"Ungrounded number '{uf['raw_token']}' at {uf['location']} (cited {uf['record_ids']}): {uf['context']}",
        )

    # Layer 4c: Landmark coverage warning (CCF-A or highest-cited study in bibliometrics.csv)
    ccf_a_rids = {_cell(b, "record_id") for b in bibliometrics if _cell(b, "ccf_tier").upper() == "A" and _cell(b, "record_id") in valid_rids}
    if ccf_a_rids and all_cited_rids and not (ccf_a_rids & all_cited_rids):
        add_issue("warning", "related_work/positioning_matrix.csv", f"None of the upstream CCF-A landmark studies ({sorted(ccf_a_rids)}) are cited in Related Work")

    # Metadata disclosure check
    disc = rw_meta.get("ai_assistance_disclosure")
    if not isinstance(disc, dict):
        add_issue(disc_sev, "related_work/rw_metadata.json", "Missing ai_assistance_disclosure object")
    else:
        if not str(disc.get("model_or_agent") or "").strip():
            add_issue(disc_sev, "related_work/rw_metadata.json", "ai_assistance_disclosure.model_or_agent is empty")
        hvs = str(disc.get("human_verification_status") or "").strip()
        if hvs not in HUMAN_VERIFICATION_STATUSES:
            add_issue(disc_sev, "related_work/rw_metadata.json", f"Invalid human_verification_status='{hvs}'")

    if args.blind_audit:
        for item in issues:
            item["message"] = _sanitize_blind_msg(item["message"])

    err_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    status = "pass" if err_count == 0 else "fail"

    report: dict[str, object] = {
        "project_dir": str(project),
        "audit_mode": "blind_audit" if args.blind_audit else "standard",
        "mode": mode,
        "gbt_profile": args.gbt_profile,
        "status": status,
        "summary": {
            "errors": err_count,
            "warnings": warn_count,
            "anti_strawman_unacknowledged": len(unack_findings),
            "numbers_checked": total_num_checked,
            "numbers_grounded": total_num_grounded,
            "numbers_ungrounded": len(all_ungrounded),
        },
        "checks": {
            "positioning_rows": len(pos_rows),
            "cited_unique_records": len(all_cited_rids),
            "rw_outline_gate_verified": snap is not None,
        },
        "issues": issues,
    }

    if args.blind_audit:
        rw_hashes: dict[str, str] = {}
        for rel_f in (
            "related_work/rw_metadata.json",
            "related_work/our_method_brief.md",
            "related_work/reasoning_graph.json",
            "related_work/positioning_matrix.csv",
            "related_work/unused_chunk_scan_report.json",
            "related_work/gate_outline_review.md",
            "related_work/gates/rw_outline.approval.json",
            "related_work/related_work.tex",
            "related_work/related_work.bib",
            "related_work/related_work_zh.md",
            "related_work/related_work_zh.docx",
        ):
            fp = project / rel_f
            if fp.is_file():
                rw_hashes[rel_f] = sha256_file(fp)
        report["artifact_hashes"] = rw_hashes
        report["upstream_bound_hashes"] = dict(snap.sha256_by_rel) if snap is not None else {}
        if args.output:
            out_p = Path(args.output).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        out_p = Path(args.output).expanduser().resolve() if args.output else (rw_dir / "related_work_lint_report.json")
        atomic_write_json(out_p, report, project_dir=project, caller="related_work_lint.py")
        record_verification_tool(rw_meta_path, "related_work_lint.py")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if err_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
