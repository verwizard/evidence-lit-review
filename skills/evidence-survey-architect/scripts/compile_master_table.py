#!/usr/bin/env python3
"""Data-typesetting decoupled cross-page LaTeX longtable, Chinese summary table, and zero-orphan BibTeX compiler."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_json,
    atomic_write_text,
    read_csv_rows,
    read_text_with_fallback,
)
from evidence_core.bibtex_utils import build_bibtex_entry_map  # noqa: E402
from evidence_core.bus_schema import record_verification_tool  # noqa: E402
from evidence_core.numeric_grounding import parse_latex_cite_keys  # noqa: E402

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
OVERFULL_RE = re.compile(r"Overfull \\hbox \((\d+(?:\.\d+)?)pt too wide\)")
MATH_SPLIT_RE = re.compile(r"(\$[^\$\n]+\$)")


def _cell(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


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


def escape_latex_preserving_math(text: str) -> str:
    """Escape LaTeX special characters outside explicit $...$ math spans and add safe line-break points."""
    parts = MATH_SPLIT_RE.split(text or "")
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        s = part.replace("\\", r"\textbackslash{}")
        s = s.replace("&", r"\&").replace("%", r"\%").replace("$", r"\$")
        s = s.replace("#", r"\#").replace("_", r"\_")
        s = s.replace("{", r"\{").replace("}", r"\}")
        s = s.replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}")
        # Add zero-cost break opportunities after /, +, and _ plus discretionary CamelCase hyphens
        s = re.sub(r"(?<=[A-Za-z0-9])/(?=[A-Za-z0-9])", r"/\\allowbreak{}", s)
        s = re.sub(r"(?<=[A-Za-z0-9])\+(?=[A-Za-z0-9])", r"+\\allowbreak{}", s)
        s = s.replace(r"\_", r"\_\allowbreak{}")
        s = re.sub(r"(?<=[a-z])(?=[A-Z])", r"\\-", s)
        out.append(s)
    return "".join(out)


def _escape_md_cell(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("|", "/")).strip()


def _build_standalone_wrapper(
    *,
    has_notation: bool,
    body_tex_name: str,
    bib_stem: str,
    natbib: bool,
    has_cjk: bool,
) -> str:
    lines = [
        r"\documentclass[10pt]{article}",
        r"\usepackage[margin=0.8in]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs,longtable,array}",
        r"\usepackage[hidelinks]{hyperref}",
    ]
    if has_cjk:
        lines.append(r"\usepackage{xeCJK}")
    else:
        lines.append(r"\usepackage[utf8]{inputenc}")
        lines.append(r"\usepackage[T1]{fontenc}")
    if natbib:
        lines.append(r"\usepackage[numbers,sort&compress]{natbib}")
        bib_style = "unsrtnat"
    else:
        bib_style = "plain"
    lines.append(r"\begin{document}")
    if has_notation:
        lines.append(r"\input{notation.tex}")
    lines.append(rf"\input{{{body_tex_name}}}")
    lines.append(rf"\bibliographystyle{{{bib_style}}}")
    lines.append(rf"\bibliography{{{bib_stem}}}")
    lines.append(r"\end{document}")
    lines.append("")
    return "\n".join(lines)


def _run_three_pass_sandbox(
    *,
    table_tex_name: str,
    table_tex_content: str,
    survey_tex_path: Path | None,
    notation_tex_path: Path | None,
    bib_name: str,
    bib_content: str,
    natbib: bool,
) -> dict[str, object]:
    combined_check_text = table_tex_content + "\n" + bib_content
    if survey_tex_path and survey_tex_path.is_file():
        combined_check_text += "\n" + read_text_with_fallback(survey_tex_path)
    has_cjk = bool(CJK_RE.search(combined_check_text))

    bibtex_bin = shutil.which("bibtex")
    xelatex_bin = shutil.which("xelatex")
    pdflatex_bin = shutil.which("pdflatex")
    tex_bin = (xelatex_bin or pdflatex_bin) if has_cjk else (pdflatex_bin or xelatex_bin)

    if not tex_bin or not bibtex_bin:
        return {
            "status": "skipped_no_tex_engine",
            "engine": tex_bin or "",
            "bibtex": bibtex_bin or "",
            "errors": [],
            "overfull_gt_10pt": [],
        }

    engine_name = Path(tex_bin).name.lower()
    use_xe_cjk = has_cjk and ("xelatex" in engine_name)

    with tempfile.TemporaryDirectory(prefix="survey_tex_sandbox_") as tmpdir:
        tmp = Path(tmpdir)
        (tmp / table_tex_name).write_text(table_tex_content, encoding="utf-8")
        (tmp / bib_name).write_text(bib_content, encoding="utf-8")
        has_notation = False
        if notation_tex_path and notation_tex_path.is_file():
            (tmp / "notation.tex").write_text(read_text_with_fallback(notation_tex_path), encoding="utf-8")
            has_notation = True

        if survey_tex_path and survey_tex_path.is_file():
            s_txt = read_text_with_fallback(survey_tex_path)
            s_txt = s_txt.replace(r"\input{survey/notation.tex}", r"\input{notation.tex}")
            s_txt = s_txt.replace(r"\input{survey/master_comparison_table.tex}", rf"\input{{{table_tex_name}}}")
            (tmp / survey_tex_path.name).write_text(s_txt, encoding="utf-8")
            body_name = survey_tex_path.name
            include_not_in_wrap = False
        else:
            body_name = table_tex_name
            include_not_in_wrap = has_notation

        wrapper = tmp / "standalone_survey_check.tex"
        wrapper.write_text(
            _build_standalone_wrapper(
                has_notation=include_not_in_wrap,
                body_tex_name=body_name,
                bib_stem=Path(bib_name).stem,
                natbib=natbib,
                has_cjk=use_xe_cjk,
            ),
            encoding="utf-8",
        )

        def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                cmd,
                cwd=tmp,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )

        p1 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])
        pb = _run([bibtex_bin, wrapper.stem])
        p2 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])
        p3 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])

        log_text = (tmp / f"{wrapper.stem}.log").read_text(encoding="utf-8", errors="replace") if (tmp / f"{wrapper.stem}.log").is_file() else ""
        blg_text = (tmp / f"{wrapper.stem}.blg").read_text(encoding="utf-8", errors="replace") if (tmp / f"{wrapper.stem}.blg").is_file() else ""

        errors: list[str] = []
        if p1.returncode != 0 or p2.returncode != 0 or p3.returncode != 0:
            errors.append(f"{engine_name} exited non-zero (rc={p1.returncode}/{p2.returncode}/{p3.returncode})")
        if pb.returncode != 0:
            errors.append(f"bibtex exited non-zero (rc={pb.returncode})")
        if "Warning--I didn't find a database entry" in blg_text:
            errors.append("BibTeX reported missing database entry in .blg")
        if "There were undefined citations" in log_text or ("Citation `" in log_text and "undefined" in log_text):
            errors.append("LaTeX reported undefined citations in .log")

        overfull_gt_10pt: list[float] = []
        for m in OVERFULL_RE.finditer(log_text):
            pts = float(m.group(1))
            if pts > 10.0:
                overfull_gt_10pt.append(pts)
        if overfull_gt_10pt:
            errors.append(f"Detected Overfull \\hbox > 10pt ({len(overfull_gt_10pt)} box(es), max={max(overfull_gt_10pt):.1f}pt)")

        return {
            "status": "pass" if not errors else "fail",
            "engine": engine_name,
            "target_compiled": body_name,
            "has_cjk": has_cjk,
            "pdf_built": (tmp / f"{wrapper.stem}.pdf").is_file(),
            "errors": errors,
            "overfull_gt_10pt": overfull_gt_10pt,
        }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--spec", help="Path to master_table_spec.json (default: <project_dir>/survey/master_table_spec.json)")
    parser.add_argument("--output-tex", help="Output LaTeX longtable path (default: <project_dir>/survey/master_comparison_table.tex)")
    parser.add_argument("--output-md", help="Output Chinese Markdown summary table (default: <project_dir>/survey/master_comparison_table_zh.md)")
    parser.add_argument("--output-bib", help="Output zero-orphan BibTeX path (default: <project_dir>/survey/survey.bib)")
    parser.add_argument("--natbib", action="store_true", help="Use natbib citation style in standalone wrapper")
    parser.add_argument("--emit-standalone", action="store_true", help="Also emit survey/survey_standalone.tex wrapper")
    parser.add_argument("--compile-check", action="store_true", help="Run atomic 3-pass sandbox TeX + BibTeX check before writing .tex")
    parser.add_argument("--report", help="JSON report output path (default: <project_dir>/survey/master_table_report.json)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    survey_dir = project / "survey"
    spec_path = Path(args.spec).expanduser().resolve() if args.spec else (survey_dir / "master_table_spec.json")
    out_tex = Path(args.output_tex).expanduser().resolve() if args.output_tex else (survey_dir / "master_comparison_table.tex")
    out_md = Path(args.output_md).expanduser().resolve() if args.output_md else (survey_dir / "master_comparison_table_zh.md")
    out_bib = Path(args.output_bib).expanduser().resolve() if args.output_bib else (survey_dir / "survey.bib")
    rep_path = Path(args.report).expanduser().resolve() if args.report else (survey_dir / "master_table_report.json")

    dag_path = survey_dir / "taxonomy_dag.json"
    map_path = survey_dir / "paper_taxonomy_map.csv"
    for req in (spec_path, dag_path, map_path):
        if not req.is_file():
            print(json.dumps({"status": "error", "error": f"Missing required input: {req}"}, ensure_ascii=False, indent=2))
            return 1

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    dag = json.loads(dag_path.read_text(encoding="utf-8"))
    map_rows = read_csv_rows(map_path)
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    bibliometrics = read_csv_rows(project / "bibliometrics.csv")

    keep_rows = [r for r in screening if _cell(r, "final_decision") == "keep" and _cell(r, "record_id")]
    keep_ids = [_cell(r, "record_id") for r in keep_rows]
    sc_by_id = {_cell(r, "record_id"): r for r in keep_rows}
    ev_by_id = {_cell(r, "record_id"): r for r in evidence if _cell(r, "record_id")}
    map_by_id = {_cell(r, "record_id"): r for r in map_rows if _cell(r, "record_id")}

    missing_in_map = [rid for rid in keep_ids if rid not in map_by_id]
    if missing_in_map:
        print(json.dumps({"status": "error", "error": f"paper_taxonomy_map.csv missing keep studies: {missing_in_map}"}, ensure_ascii=False, indent=2))
        return 1

    entries_by_key, _, row_by_key = build_bibtex_entry_map(ref_map, screening, bibliometrics, escape_tex_specials=True)
    key_by_rid = {_cell(r, "record_id"): k for k, r in row_by_key.items()}
    bad_rids = _load_failed_citation_ids(project)

    blocked = [{"record_id": rid, "status": bad_rids[rid]} for rid in keep_ids if rid in bad_rids]
    if blocked:
        rep = {"project_dir": str(project), "status": "fail", "blocked_citations": blocked}
        atomic_write_json(rep_path, rep, project_dir=project, caller="compile_master_table.py")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1

    # Leaf title lookup & ordering
    primary_nodes = (dag.get("primary_axis") or {}).get("nodes") or []
    leaf_order: dict[str, int] = {}
    leaf_titles_en: dict[str, str] = {}
    leaf_titles_zh: dict[str, str] = {}
    for idx, nd in enumerate(primary_nodes):
        if isinstance(nd, dict) and nd.get("id"):
            nid = str(nd["id"])
            leaf_order[nid] = idx
            leaf_titles_en[nid] = str(nd.get("title_en") or nid)
            leaf_titles_zh[nid] = str(nd.get("title_zh") or nd.get("title_en") or nid)

    def _ref_num_int(rid: str) -> int:
        m = re.search(r"\d+", _cell(map_by_id.get(rid, {}), "ref_no"))
        return int(m.group(0)) if m else 9999

    ordered_rids = sorted(
        keep_ids,
        key=lambda rid: (
            leaf_order.get(_cell(map_by_id[rid], "primary_leaf_id"), 999),
            _cell(sc_by_id[rid], "year"),
            _ref_num_int(rid),
        ),
    )

    cols = spec.get("columns") if isinstance(spec.get("columns"), list) else []
    col_specs_tex = [
        rf">{{\raggedright\arraybackslash\hspace{{0pt}}}}p{{{float(c.get('width_textwidth') or 0.14):.2f}\textwidth}}"
        for c in cols
    ]
    headers_en = [escape_latex_preserving_math(str(c.get("header_en") or c.get("key"))) for c in cols]
    headers_zh = [_escape_md_cell(str(c.get("header_zh") or c.get("header_en") or c.get("key"))) for c in cols]
    ncols = len(cols)
    caption_en = escape_latex_preserving_math(str(spec.get("table_title_en") or "Master Comparison of Included Studies"))
    label_tex = str(spec.get("label") or "tab:survey_master_comparison")

    tex_lines = [
        "% Auto-generated by evidence-survey-architect compile_master_table.py — do not hand-edit",
        r"{\small",
        r"\setlength{\tabcolsep}{4pt}",
        r"\emergencystretch=2em",
        rf"\begin{{longtable}}{{{''.join(col_specs_tex)}}}",
        rf"\caption{{{caption_en}}}\label{{{label_tex}}} \\",
        r"\toprule",
        " & ".join(rf"\textbf{{{h}}}" for h in headers_en) + r" \\",
        r"\midrule",
        r"\endfirsthead",
        rf"\multicolumn{{{ncols}}}{{l}}{{\textit{{Continued from previous page — Table~\ref{{{label_tex}}}}}}} \\",
        r"\toprule",
        " & ".join(rf"\textbf{{{h}}}" for h in headers_en) + r" \\",
        r"\midrule",
        r"\endhead",
        r"\midrule",
        rf"\multicolumn{{{ncols}}}{{r}}{{\textit{{Continued on next page}}}} \\",
        r"\endfoot",
        r"\bottomrule",
        r"\endlastfoot",
    ]

    md_lines = [
        "| " + " | ".join(headers_zh) + " |",
        "|" + "|".join(["---"] * ncols) + "|",
    ]

    table_cite_keys: list[str] = []
    for rid in ordered_rids:
        mp = map_by_id[rid]
        sc = sc_by_id[rid]
        ev = ev_by_id.get(rid, {})
        ckey = key_by_rid.get(rid) or _cell(mp, "cite_key")
        if ckey not in entries_by_key:
            print(json.dumps({"status": "error", "error": f"Cite key '{ckey}' for {rid} missing from reference_map.csv"}, ensure_ascii=False, indent=2))
            return 1
        table_cite_keys.append(ckey)
        ref_no = _cell(mp, "ref_no")
        lid = _cell(mp, "primary_leaf_id")
        first_author = (_cell(sc, "authors").split(";")[0].split(",")[0].strip() or rid)
        if not CJK_RE.search(first_author):
            first_author = first_author.split()[-1]

        row_cells_tex: list[str] = []
        row_cells_md: list[str] = []
        for c in cols:
            ck = str(c.get("key") or "")
            if ck == "study_ref":
                fa_tex = escape_latex_preserving_math(first_author) if not CJK_RE.search(first_author) else rid
                row_cells_tex.append(rf"{fa_tex}~\cite{{{ckey}}}")
                row_cells_md.append(_escape_md_cell(f"{first_author} {ref_no}"))
            elif ck == "primary_leaf":
                row_cells_tex.append(escape_latex_preserving_math(f"{lid}: {leaf_titles_en.get(lid, lid)}"))
                row_cells_md.append(_escape_md_cell(f"{lid} {leaf_titles_zh.get(lid, lid)}"))
            else:
                val = _cell(mp, ck) or _cell(ev, ck) or _cell(sc, ck) or "—"
                row_cells_tex.append(escape_latex_preserving_math(val))
                row_cells_md.append(_escape_md_cell(val))

        tex_lines.append(" & ".join(row_cells_tex) + r" \\")
        md_lines.append("| " + " | ".join(row_cells_md) + " |")

    tex_lines.extend([r"\end{longtable}", r"}", ""])
    table_tex_str = "\n".join(tex_lines)
    table_md_str = "\n".join(md_lines) + "\n"

    # Build zero-orphan survey.bib covering table + survey.tex (if present)
    survey_tex_p = survey_dir / "survey.tex"
    extra_keys: list[str] = []
    if survey_tex_p.is_file():
        extra_keys = parse_latex_cite_keys(read_text_with_fallback(survey_tex_p))

    all_cited_keys = list(dict.fromkeys([*table_cite_keys, *extra_keys]))
    unresolved_keys = [k for k in all_cited_keys if k not in entries_by_key]
    if unresolved_keys:
        rep = {"project_dir": str(project), "status": "fail", "unresolved_cite_keys": unresolved_keys}
        atomic_write_json(rep_path, rep, project_dir=project, caller="compile_master_table.py")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1

    bib_blocks = [entries_by_key[k] for k in all_cited_keys]
    bib_str = "\n\n".join(bib_blocks) + "\n"

    compile_res: dict[str, object] = {"status": "not_requested"}
    if args.compile_check:
        compile_res = _run_three_pass_sandbox(
            table_tex_name=out_tex.name,
            table_tex_content=table_tex_str,
            survey_tex_path=survey_tex_p if survey_tex_p.is_file() else None,
            notation_tex_path=survey_dir / "notation.tex",
            bib_name=out_bib.name,
            bib_content=bib_str,
            natbib=args.natbib,
        )
        if compile_res.get("status") == "fail":
            # Atomic trial failure: DO NOT overwrite existing master_comparison_table.tex!
            rep = {
                "project_dir": str(project),
                "status": "fail",
                "atomic_preserve": True,
                "compile_check": compile_res,
            }
            atomic_write_json(rep_path, rep, project_dir=project, caller="compile_master_table.py")
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 1

    atomic_write_text(out_tex, table_tex_str, encoding="utf-8", project_dir=project, caller="compile_master_table.py")
    atomic_write_text(out_md, table_md_str, encoding="utf-8", project_dir=project, caller="compile_master_table.py")
    atomic_write_text(out_bib, bib_str, encoding="utf-8", project_dir=project, caller="compile_master_table.py")

    standalone_str = ""
    if args.emit_standalone:
        has_cjk = bool(CJK_RE.search(bib_str) or CJK_RE.search(table_tex_str))
        has_not = (survey_dir / "notation.tex").is_file()
        target_body = survey_tex_p.name if survey_tex_p.is_file() else out_tex.name
        standalone_p = survey_dir / "survey_standalone.tex"
        atomic_write_text(
            standalone_p,
            _build_standalone_wrapper(
                has_notation=has_not and (target_body == out_tex.name),
                body_tex_name=target_body,
                bib_stem=out_bib.stem,
                natbib=args.natbib,
                has_cjk=has_cjk,
            ),
            encoding="utf-8",
            project_dir=project,
            caller="compile_master_table.py",
        )
        standalone_str = str(standalone_p)

    report = {
        "project_dir": str(project),
        "status": "pass",
        "rows_compiled": len(ordered_rids),
        "columns_compiled": ncols,
        "emitted_bib_entries": len(all_cited_keys),
        "orphan_bib_entries": 0,
        "output_tex": str(out_tex),
        "output_md": str(out_md),
        "output_bib": str(out_bib),
        "standalone_tex": standalone_str,
        "compile_check": compile_res,
    }
    atomic_write_json(rep_path, report, project_dir=project, caller="compile_master_table.py")
    record_verification_tool(survey_dir / "survey_metadata.json", "compile_master_table.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
