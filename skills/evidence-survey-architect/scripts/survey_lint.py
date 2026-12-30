#!/usr/bin/env python3
"""Five-layer deterministic verifier for evidence-survey-architect (supports --export-docx & --blind-audit)."""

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

from check_notation_drift import evaluate_notation_registry_and_drafts  # noqa: E402
from check_taxonomy_coverage import evaluate_taxonomy_coverage  # noqa: E402
from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_json,
    read_text_with_fallback,
    sha256_file,
)
from evidence_core.bibtex_utils import parse_bibtex_entries  # noqa: E402
from evidence_core.bus_schema import (  # noqa: E402
    HUMAN_VERIFICATION_STATUSES,
    record_verification_tool,
    verify_bus_compatibility,
)
from evidence_core.docx_ooxml import export_markdown_to_thesis_docx, verify_docx_ooxml  # noqa: E402
from evidence_core.gate_lock import GateError, verify_upstream_gates  # noqa: E402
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

BACKTICK_REF_RE = re.compile(r"`\[(\d+)\]`")
PLACEHOLDER_RESIDUE_RE = re.compile(
    r"<RECORD_[A-Z0-9_]+>|【待补充】|\[请填写\]|\bTBD\b|\bTODO\b|待核实|待补充|此处建议配图|（仅作示例）|（模拟数据）",
    re.IGNORECASE,
)
AI_DISCLOSURE_RE = re.compile(
    r"Cochrane[\s\-]+RAISE|PRISMA-AI|human_verification_status|人工复核|AI\s*辅助",
    re.IGNORECASE,
)
INPUT_MASTER_TABLE_RE = re.compile(r"\\input\{(?:survey/)?master_comparison_table(?:\.tex)?\}")
OPEN_CHALLENGES_EN_RE = re.compile(r"\\(?:section|subsection)\*?\{[^}]*(?:challenge|future|open|direction|outlook|roadmap)[^}]*\}", re.IGNORECASE)
OPEN_CHALLENGES_ZH_RE = re.compile(r"^#{2,3}\s+.*(?:挑战|展望|未来|开放问题|研究方向|趋势)", re.MULTILINE)
GBT_CARRIER_RE = re.compile(r"\[(?:J|C|M|D|PP|DS|EB|R|S|P|N|A|CM)(?:/OL)?\]")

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


def _cell(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


def _strip_heading_lines(text: str, *, is_latex: bool) -> str:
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
    protected = re.sub(
        r"\b(et\s+al|Sec|Secs|Tab|Tabs|Fig|Figs|Eq|Eqs|App|pp|vs|e\.g|i\.e)\.",
        r"\1<DOT>",
        para,
        flags=re.IGNORECASE,
    )
    return [s.replace("<DOT>", ".").strip() for s in SENTENCE_SPLIT_RE.split(protected) if s.strip()]


def _check_laundry_list_paragraphs(text: str, *, is_latex: bool) -> list[str]:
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
        streak = 0
        max_streak = 0
        for s in _split_prose_sentences(p):
            if pat.search(s):
                streak += 1
                max_streak = max(max_streak, streak)
            else:
                streak = 0
        if max_streak >= 3:
            warnings.append(f"Paragraph {p_idx} has {max_streak} consecutive single-paper lead sentences (laundry-list pattern)")
    return warnings


def _verify_prose_numbers(
    text: str,
    *,
    is_latex: bool,
    surface: str,
    key_to_rid: dict[str, str],
    ref_to_rid: dict[int, str],
    index_by_rid: dict[str, object],
) -> tuple[int, int, list[dict[str, object]]]:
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
        if not p or p.startswith(("|", "\\begin{longtable}", "\\begin{table")):
            continue
        for s_idx, sent in enumerate(_split_prose_sentences(p), start=1):
            if is_latex:
                ckeys = parse_latex_cite_keys(sent)
                rids = [key_to_rid[k] for k in ckeys if k in key_to_rid]
                clean_sent = clean_latex_prose_for_grounding(sent)
            else:
                rnums = sorted(parse_refs_from_text(sent))
                rids = [ref_to_rid[n] for n in rnums if n in ref_to_rid]
                clean_sent = sent
            if not rids:
                continue
            indices = [index_by_rid[r] for r in dict.fromkeys(rids) if r in index_by_rid]
            if not indices:
                continue
            c, g = verify_text_candidates(
                clean_sent,
                indices,
                surface=surface,
                location=f"para_{p_idx}_sent_{s_idx}",
                record_ids=list(dict.fromkeys(rids)),
                tier_counts=tier_counts,
                ungrounded_out=ungrounded,
            )
            total_chk += c
            total_grd += g
    return total_chk, total_grd, ungrounded


def _load_failed_citation_ids(project: Path) -> dict[str, str]:
    rep_path = project / "citation_verification_report.json"
    if not rep_path.is_file():
        return {}
    try:
        payload = json.loads(rep_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    bad: dict[str, str] = {}
    for rec in payload.get("records") or []:
        if not isinstance(rec, dict):
            continue
        rid = str(rec.get("record_id") or "").strip()
        status = str(rec.get("status") or "").strip()
        if rid and (rec.get("is_retracted") or status in {"retracted", "title_mismatch_chimera", "not_found"}):
            bad[rid] = "retracted" if rec.get("is_retracted") else status
    return bad


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--mode", choices=("auto", "latex-survey", "zh-survey", "both"), default="auto")
    parser.add_argument("--gbt-profile", choices=("2025", "2015"), default="2025")
    parser.add_argument("--export-docx", action="store_true", help="Compile survey/survey_zh.docx via Pandoc + stdlib OOXML")
    parser.add_argument("--require-pandoc", action="store_true", help="With --export-docx, fail if Pandoc is missing")
    parser.add_argument("--verify-xml", action="store_true", help="Verify OOXML dual fonts, 2-char indent, 3-line tables, and OMML")
    parser.add_argument("--strict", action="store_true", help="Escalate laundry-list, disclosure, acronym, and grounding issues to errors")
    parser.add_argument("--blind-audit", action="store_true", help="Run zero-write blank-context verification")
    parser.add_argument("--output", help="Optional JSON report path")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    survey_dir = project / "survey"
    issues: list[dict[str, str]] = []

    def add_issue(severity: str, file_rel: str, message: str) -> None:
        eff_sev = "error" if (args.strict and severity == "strict_error") else ("warning" if severity == "strict_error" else severity)
        issues.append({"severity": eff_sev, "file": file_rel, "message": message})

    ok_bus, bus_errs = verify_bus_compatibility(project)
    if not ok_bus:
        for bm in bus_errs:
            add_issue("error", "metadata.json", bm)

    meta_path = survey_dir / "survey_metadata.json"
    survey_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    eff_mode = args.mode
    if eff_mode == "auto":
        eff_mode = str(survey_meta.get("mode") or "both")
        if eff_mode not in {"latex-survey", "zh-survey", "both"}:
            eff_mode = "both"

    # Layer 1: Zero-TOCTOU SHA-256 Gate Lock verification
    approval_path = survey_dir / "gates" / "survey_architecture.approval.json"
    snap = None
    upstream_bound_hashes: dict[str, str] = {}
    gate_verified = False
    try:
        snap = verify_upstream_gates(project, approval_path, expected_gate_id="survey_architecture")
        if str(snap.approval.get("choice")) != "APPROVE_ARCHITECTURE":
            add_issue("error", "survey/gates/survey_architecture.approval.json", f"Gate choice '{snap.approval.get('choice')}' is not APPROVE_ARCHITECTURE")
        else:
            gate_verified = True
        upstream_bound_hashes = dict(snap.sha256_by_rel)
    except GateError as exc:
        add_issue("error", "survey/gates/survey_architecture.approval.json", str(exc))

    if snap is not None:
        screening = snap.read_csv("screening.csv")
        ref_map = snap.read_csv("reference_map.csv")
        dag = json.loads(snap.read_text("survey/taxonomy_dag.json"))
        map_rows = snap.read_csv("survey/paper_taxonomy_map.csv")
        registry = json.loads(snap.read_text("survey/notation_registry.json"))
    else:
        from evidence_core.atomic_io import read_csv_rows  # noqa: E402

        screening = read_csv_rows(project / "screening.csv")
        ref_map = read_csv_rows(project / "reference_map.csv")
        dag = json.loads((survey_dir / "taxonomy_dag.json").read_text(encoding="utf-8")) if (survey_dir / "taxonomy_dag.json").is_file() else {}
        map_rows = read_csv_rows(survey_dir / "paper_taxonomy_map.csv")
        registry = json.loads((survey_dir / "notation_registry.json").read_text(encoding="utf-8")) if (survey_dir / "notation_registry.json").is_file() else {}

    keep_ids = [_cell(r, "record_id") for r in screening if _cell(r, "final_decision") == "keep" and _cell(r, "record_id")]
    keep_set = set(keep_ids)
    key_to_rid = {_cell(r, "cite_key"): _cell(r, "record_id") for r in ref_map if _cell(r, "cite_key")}
    ref_to_rid: dict[int, str] = {}
    for r in ref_map:
        m = re.search(r"\d+", _cell(r, "ref_no"))
        if m:
            ref_to_rid[int(m.group(0))] = _cell(r, "record_id")
    bad_rids = _load_failed_citation_ids(project)

    # Layer 2: 100% Taxonomy DAG & Master Table Closure
    tax_rep = evaluate_taxonomy_coverage(dag=dag, map_rows=map_rows, screening_rows=screening)
    for err in tax_rep.get("errors") or []:
        add_issue("error", "survey/paper_taxonomy_map.csv", str(err))
    for wrn in tax_rep.get("warnings") or []:
        add_issue("warning", "survey/paper_taxonomy_map.csv", str(wrn))

    tex_path = survey_dir / "survey.tex"
    table_tex_path = survey_dir / "master_comparison_table.tex"
    bib_path = survey_dir / "survey.bib"
    md_path = survey_dir / "survey_zh.md"
    docx_path = survey_dir / "survey_zh.docx"

    tex_text = read_text_with_fallback(tex_path) if tex_path.is_file() else None
    table_tex_text = read_text_with_fallback(table_tex_path) if table_tex_path.is_file() else None
    md_text = read_text_with_fallback(md_path) if md_path.is_file() else None

    docx_verify_summary: dict[str, object] | None = None
    if args.export_docx and not args.blind_audit and eff_mode in {"zh-survey", "both"}:
        rc_dx, rep_dx = export_markdown_to_thesis_docx(
            project,
            in_md=md_path,
            out_docx=docx_path,
            rep_path=survey_dir / "docx_export_report.json",
            verify_xml=args.verify_xml,
            require_pandoc=args.require_pandoc,
            caller="survey_lint.py:--export-docx",
        )
        if rc_dx != 0:
            add_issue("error", "survey/survey_zh.docx", f"DOCX export failed: {rep_dx}")
        elif isinstance(rep_dx.get("verify_xml"), dict):
            docx_verify_summary = dict(rep_dx["verify_xml"])
    elif args.verify_xml and docx_path.is_file():
        v_res = verify_docx_ooxml(docx_path)
        docx_verify_summary = dict(v_res)
        if v_res.get("status") != "pass":
            add_issue("error", "survey/survey_zh.docx", f"OOXML verification failed: {v_res.get('errors')}")

    # Check LaTeX deliverables
    cited_records_union: set[str] = set()
    if eff_mode in {"latex-survey", "both"}:
        if not tex_path.is_file() or tex_text is None:
            add_issue("error", "survey/survey.tex", "Missing survey/survey.tex for latex-survey mode")
        if not table_tex_path.is_file() or table_tex_text is None:
            add_issue("error", "survey/master_comparison_table.tex", "Missing survey/master_comparison_table.tex")
        if not bib_path.is_file():
            add_issue("error", "survey/survey.bib", "Missing survey/survey.bib")

        if tex_text is not None:
            if PLACEHOLDER_RESIDUE_RE.search(tex_text):
                add_issue("error", "survey/survey.tex", "Detected unedited placeholder or AI-residue marker in survey.tex")
            if not INPUT_MASTER_TABLE_RE.search(strip_latex_comments(tex_text)):
                add_issue("error", "survey/survey.tex", "survey.tex must include \\input{master_comparison_table.tex}")
            if not OPEN_CHALLENGES_EN_RE.search(strip_latex_comments(tex_text)):
                add_issue("strict_error", "survey/survey.tex", "survey.tex lacks an Open Challenges / Future Directions section")
            for lw in _check_laundry_list_paragraphs(tex_text, is_latex=True):
                add_issue("strict_error", "survey/survey.tex", lw)

            prose_keys = set(parse_latex_cite_keys(tex_text))
            table_keys = set(parse_latex_cite_keys(table_tex_text or ""))
            combined_keys = prose_keys | table_keys

            unresolved = sorted(k for k in combined_keys if k not in key_to_rid)
            if unresolved:
                add_issue("error", "survey/survey.tex", f"Unresolved LaTeX citation keys not in reference_map.csv: {unresolved}")

            prose_rids = {key_to_rid[k] for k in prose_keys if k in key_to_rid}
            table_rids = {key_to_rid[k] for k in table_keys if k in key_to_rid}
            cited_records_union.update(prose_rids | table_rids)

            missing_prose = sorted(keep_set - prose_rids)
            if missing_prose:
                add_issue("error", "survey/survey.tex", f"Survey prose omits {len(missing_prose)} kept study(ies) (100% coverage required): {missing_prose}")
            missing_table = sorted(keep_set - table_rids)
            if missing_table:
                add_issue("error", "survey/master_comparison_table.tex", f"Master longtable omits {len(missing_table)} kept study(ies): {missing_table}")

            retracted_used = sorted(rid for rid in (prose_rids | table_rids) if rid in bad_rids)
            if retracted_used:
                add_issue("error", "survey/survey.tex", f"Survey cites retracted or failed-verification record(s): {retracted_used}")

            if bib_path.is_file():
                bib_entries = parse_bibtex_entries(read_text_with_fallback(bib_path))
                bib_keys = {str(e.get("_key") or "") for e in bib_entries if e.get("_key")}
                missing_bib = sorted(combined_keys - bib_keys)
                orphan_bib = sorted(bib_keys - combined_keys)
                if missing_bib:
                    add_issue("error", "survey/survey.bib", f"Cited keys missing from survey.bib: {missing_bib}")
                if orphan_bib:
                    add_issue("error", "survey/survey.bib", f"Orphan BibTeX entries in survey.bib: {orphan_bib}")

    # Check Chinese deliverables
    if eff_mode in {"zh-survey", "both"}:
        if not md_path.is_file() or md_text is None:
            add_issue("error", "survey/survey_zh.md", "Missing survey/survey_zh.md for zh-survey mode")
        else:
            if PLACEHOLDER_RESIDUE_RE.search(md_text):
                add_issue("error", "survey/survey_zh.md", "Detected unedited placeholder or AI-residue marker in survey_zh.md")
            if BACKTICK_REF_RE.search(md_text):
                add_issue("error", "survey/survey_zh.md", "Backtick-wrapped `[N]` citations are forbidden in survey_zh.md")
            if not AI_DISCLOSURE_RE.search(md_text):
                add_issue("strict_error", "survey/survey_zh.md", "survey_zh.md missing Cochrane RAISE / PRISMA-AI disclosure section")
            if not OPEN_CHALLENGES_ZH_RE.search(md_text):
                add_issue("strict_error", "survey/survey_zh.md", "survey_zh.md lacks an Open Challenges / Future Directions (挑战与展望) section")
            if "|---|" not in md_text:
                add_issue("error", "survey/survey_zh.md", "survey_zh.md must embed a Markdown summary comparison table")
            for lw in _check_laundry_list_paragraphs(md_text, is_latex=False):
                add_issue("strict_error", "survey/survey_zh.md", lw)

            ref_cut = REF_HEADING_RE.search(md_text)
            if not ref_cut:
                add_issue("error", "survey/survey_zh.md", "Missing '## 参考文献' section in survey_zh.md")
            else:
                prose_part = md_text[: ref_cut.start()]
                bib_part = md_text[ref_cut.end() :]
                cited_nums = parse_refs_from_text(prose_part)
                zh_rids = {ref_to_rid[n] for n in cited_nums if n in ref_to_rid}
                cited_records_union.update(zh_rids)
                unknown_nums = sorted(n for n in cited_nums if n not in ref_to_rid)
                if unknown_nums:
                    add_issue("error", "survey/survey_zh.md", f"Inline [N] citations not in reference_map.csv: {unknown_nums}")
                missing_zh = sorted(keep_set - zh_rids)
                if missing_zh:
                    add_issue("error", "survey/survey_zh.md", f"survey_zh.md omits {len(missing_zh)} kept study(ies) (100% coverage required): {missing_zh}")

                bib_lines = [ln.strip() for ln in bib_part.splitlines() if re.match(r"^\[\d+\]\s+", ln.strip())]
                if len(bib_lines) != len(keep_set):
                    add_issue("error", "survey/survey_zh.md", f"Bibliography count ({len(bib_lines)}) does not match kept studies ({len(keep_set)})")
                for bl in bib_lines:
                    if not GBT_CARRIER_RE.search(bl):
                        add_issue("error", "survey/survey_zh.md", f"Bibliography entry missing GB/T 7714 carrier tag: {bl[:80]}")
                    if args.gbt_profile == "2025" and "/OL]" in bl and not re.search(r"\[\d{4}-\d{2}-\d{2}\]", bl):
                        add_issue("strict_error", "survey/survey_zh.md", f"GB/T 7714-2025 online entry missing [YYYY-MM-DD] access date: {bl[:80]}")

    # Layer 3: Notation & Acronym Zero-Drift
    not_rep = evaluate_notation_registry_and_drafts(
        registry=registry,
        tex_text=tex_text if eff_mode in {"latex-survey", "both"} else None,
        zh_md_text=md_text if eff_mode in {"zh-survey", "both"} else None,
        scan_drafts=True,
        strict=args.strict,
    )
    for err in not_rep.get("errors") or []:
        add_issue("error", "survey/notation_registry.json", str(err))
    for wrn in not_rep.get("warnings") or []:
        add_issue("warning", "survey/notation_registry.json", str(wrn))

    # Layer 4: Metadata AI Disclosure check
    disc = survey_meta.get("ai_assistance_disclosure") if isinstance(survey_meta.get("ai_assistance_disclosure"), dict) else {}
    hvs = str(disc.get("human_verification_status") or "")
    if hvs not in HUMAN_VERIFICATION_STATUSES:
        add_issue("strict_error", "survey/survey_metadata.json", f"Invalid or missing human_verification_status='{hvs}'")

    # Layer 5: 4-Tier Quantitative Numeric Grounding
    cache_dir = project / "_fulltext_cache"
    index_by_rid: dict[str, object] = {}
    for rid in keep_ids:
        idx = load_cache_index(cache_dir, rid)
        if idx is not None:
            index_by_rid[rid] = idx

    numbers_checked = 0
    numbers_grounded = 0
    all_ungrounded: list[dict[str, object]] = []
    if eff_mode in {"latex-survey", "both"} and tex_text is not None:
        c, g, ug = _verify_prose_numbers(
            tex_text,
            is_latex=True,
            surface="survey/survey.tex",
            key_to_rid=key_to_rid,
            ref_to_rid=ref_to_rid,
            index_by_rid=index_by_rid,
        )
        numbers_checked += c
        numbers_grounded += g
        all_ungrounded.extend(ug)
    if eff_mode in {"zh-survey", "both"} and md_text is not None:
        c, g, ug = _verify_prose_numbers(
            md_text,
            is_latex=False,
            surface="survey/survey_zh.md",
            key_to_rid=key_to_rid,
            ref_to_rid=ref_to_rid,
            index_by_rid=index_by_rid,
        )
        numbers_checked += c
        numbers_grounded += g
        all_ungrounded.extend(ug)

    for ug_item in all_ungrounded:
        add_issue(
            "strict_error",
            str(ug_item["surface"]),
            f"Ungrounded quantitative number '{ug_item['raw_token']}' at {ug_item['location']} for {ug_item['record_ids']}: {ug_item['context']}",
        )

    artifact_hashes: dict[str, str] = {}
    for rel in (
        "survey/survey_metadata.json",
        "survey/taxonomy_dag.json",
        "survey/paper_taxonomy_map.csv",
        "survey/notation_registry.json",
        "survey/notation.tex",
        "survey/master_table_spec.json",
        "survey/gate_architecture_review.md",
        "survey/gates/survey_architecture.approval.json",
        "survey/master_comparison_table.tex",
        "survey/master_comparison_table_zh.md",
        "survey/survey.tex",
        "survey/survey.bib",
        "survey/survey_zh.md",
        "survey/survey_zh.docx",
    ):
        fp = project / rel
        if fp.is_file():
            artifact_hashes[rel] = sha256_file(fp)

    err_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    report = {
        "project_dir": str(project),
        "audit_mode": "blind_audit" if args.blind_audit else "standard",
        "mode": eff_mode,
        "gbt_profile": args.gbt_profile,
        "status": "pass" if err_count == 0 else "fail",
        "summary": {
            "errors": err_count,
            "warnings": warn_count,
            "primary_coverage_ratio": tax_rep["summary"]["primary_coverage_ratio"],
            "macros_checked": not_rep["summary"]["macros_registered"],
            "notation_drifts": not_rep["summary"]["drift_findings_count"],
            "numbers_checked": numbers_checked,
            "numbers_grounded": numbers_grounded,
            "numbers_ungrounded": len(all_ungrounded),
        },
        "checks": {
            "keep_studies": len(keep_ids),
            "cited_unique_records": len(cited_records_union),
            "taxonomy_leaves": tax_rep["summary"]["leaf_count"],
            "survey_architecture_gate_verified": gate_verified,
            **({"docx_verify_xml": docx_verify_summary} if docx_verify_summary is not None else {}),
        },
        "issues": issues,
        "artifact_hashes": artifact_hashes,
        "upstream_bound_hashes": upstream_bound_hashes,
    }

    if args.output:
        out_p = Path(args.output).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif not args.blind_audit:
        atomic_write_json(survey_dir / "survey_lint_report.json", report, project_dir=project, caller="survey_lint.py")
        record_verification_tool(meta_path, "survey_lint.py")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if err_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
