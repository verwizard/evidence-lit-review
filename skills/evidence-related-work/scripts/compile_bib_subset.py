#!/usr/bin/env python3
"""Zero-orphan LaTeX/BibTeX subset compiler with CiteAnchor abstention and optional sandbox TeX compile check."""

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


def _cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def _load_failed_citation_ids(project: Path) -> dict[str, str]:
    """Return record_id -> failure status from citation_verification_report.json."""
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


def _build_standalone_tex(tex_filename: str, bib_stem: str, *, natbib: bool, has_cjk: bool) -> str:
    pkg_lines = [
        r"\documentclass[10pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage[hidelinks]{hyperref}",
    ]
    if has_cjk:
        pkg_lines.append(r"\usepackage{xeCJK}")
    else:
        pkg_lines.append(r"\usepackage[utf8]{inputenc}")
        pkg_lines.append(r"\usepackage[T1]{fontenc}")
    if natbib:
        pkg_lines.append(r"\usepackage[numbers,sort&compress]{natbib}")
        bib_style = "unsrtnat"
    else:
        bib_style = "plain"

    return "\n".join(
        [
            *pkg_lines,
            r"\begin{document}",
            rf"\input{{{tex_filename}}}",
            rf"\bibliographystyle{{{bib_style}}}",
            rf"\bibliography{{{bib_stem}}}",
            r"\end{document}",
            "",
        ]
    )


def _run_sandbox_compile(tex_path: Path, bib_path: Path, *, natbib: bool) -> dict[str, object]:
    bib_text = read_text_with_fallback(bib_path)
    tex_text = read_text_with_fallback(tex_path)
    has_cjk = bool(CJK_RE.search(bib_text) or CJK_RE.search(tex_text))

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

    with tempfile.TemporaryDirectory(prefix="rw_tex_sandbox_") as tmpdir:
        tmp = Path(tmpdir)
        (tmp / tex_path.name).write_text(tex_text, encoding="utf-8")
        # If falling back to pdflatex with CJK in bib, keep UTF-8 as-is; XeLaTeX handles CJK natively.
        (tmp / bib_path.name).write_text(bib_text, encoding="utf-8")
        wrapper = tmp / "standalone_check.tex"
        wrapper.write_text(
            _build_standalone_tex(tex_path.name, bib_path.stem, natbib=natbib, has_cjk=use_xe_cjk),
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
                timeout=90,
            )

        p1 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])
        pb = _run([bibtex_bin, "standalone_check"])
        p2 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])
        p3 = _run([tex_bin, "-interaction=nonstopmode", "-halt-on-error", wrapper.name])

        log_text = (tmp / "standalone_check.log").read_text(encoding="utf-8", errors="replace") if (tmp / "standalone_check.log").is_file() else ""
        blg_text = (tmp / "standalone_check.blg").read_text(encoding="utf-8", errors="replace") if (tmp / "standalone_check.blg").is_file() else ""

        errors: list[str] = []
        if p1.returncode != 0 or p2.returncode != 0 or p3.returncode != 0:
            errors.append(f"{engine_name} exited non-zero (rc={p1.returncode}/{p2.returncode}/{p3.returncode})")
        if pb.returncode != 0:
            errors.append(f"bibtex exited non-zero (rc={pb.returncode})")
        if "Warning--I didn't find a database entry" in blg_text:
            errors.append("BibTeX reported missing database entry in .blg")
        if "There were undefined citations" in log_text or "Citation `" in log_text and "undefined" in log_text:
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
            "has_cjk": has_cjk,
            "pdf_built": (tmp / "standalone_check.pdf").is_file(),
            "errors": errors,
            "overfull_gt_10pt": overfull_gt_10pt,
        }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--tex-file", help="Path to related_work.tex (default: <project_dir>/related_work/related_work.tex)")
    parser.add_argument("--output-bib", help="Output .bib path (default: <project_dir>/related_work/related_work.bib)")
    parser.add_argument("--natbib", action="store_true", help="Emit natbib-compatible standalone wrapper (unsrtnat)")
    parser.add_argument("--emit-standalone", action="store_true", help="Also write related_work_standalone.tex preview wrapper")
    parser.add_argument("--compile-check", action="store_true", help="Run isolated sandbox pdflatex/xelatex + bibtex compilation check")
    parser.add_argument("--report", help="JSON report output path (default: <project_dir>/related_work/bib_compile_report.json)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    rw_dir = project / "related_work"
    tex_path = Path(args.tex_file).expanduser().resolve() if args.tex_file else (rw_dir / "related_work.tex")
    out_bib = Path(args.output_bib).expanduser().resolve() if args.output_bib else (rw_dir / "related_work.bib")
    rep_path = Path(args.report).expanduser().resolve() if args.report else (rw_dir / "bib_compile_report.json")

    if not tex_path.is_file():
        print(json.dumps({"status": "error", "error": f"Missing LaTeX input file: {tex_path}"}, ensure_ascii=False, indent=2))
        return 1

    ref_map = read_csv_rows(project / "reference_map.csv")
    screening = read_csv_rows(project / "screening.csv")
    bibliometrics = read_csv_rows(project / "bibliometrics.csv")
    if not ref_map:
        print(json.dumps({"status": "error", "error": "Upstream reference_map.csv is empty or missing"}, ensure_ascii=False, indent=2))
        return 1

    entries_by_key, _, row_by_key = build_bibtex_entry_map(ref_map, screening, bibliometrics, escape_tex_specials=True)
    # Build lowercase alias index for ambiguity/near-miss detection (CiteAnchor abstention)
    lower_to_keys: dict[str, list[str]] = {}
    for k in entries_by_key:
        lower_to_keys.setdefault(k.lower(), []).append(k)

    tex_raw = read_text_with_fallback(tex_path)
    cited_ordered = list(dict.fromkeys(parse_latex_cite_keys(tex_raw)))
    if not cited_ordered:
        print(json.dumps({"status": "error", "error": f"No \\cite*{{...}} keys found in {tex_path.name}"}, ensure_ascii=False, indent=2))
        return 1

    bad_rids = _load_failed_citation_ids(project)
    subset_blocks: list[str] = []
    abstention_items: list[dict[str, object]] = []
    blocked_citations: list[dict[str, object]] = []

    for key in cited_ordered:
        if key not in entries_by_key:
            near = lower_to_keys.get(key.lower(), [])
            if not near:
                prefix = re.sub(r"[^a-z]", "", key.lower())[:6]
                near = [k for k in entries_by_key if prefix and prefix in k.lower()][:3]
            abstention_items.append(
                {
                    "cited_key": key,
                    "reason": "unresolved_or_ambiguous_cite_key",
                    "candidate_keys": near,
                    "action_required": "Resolve exact canonical cite_key in reference_map.csv or add missing paper via upstream evidence-lit-review.",
                }
            )
            continue
        row = row_by_key[key]
        rid = _cell(row, "record_id")
        if rid in bad_rids:
            blocked_citations.append(
                {
                    "cited_key": key,
                    "record_id": rid,
                    "verification_status": bad_rids[rid],
                }
            )
            continue
        subset_blocks.append(entries_by_key[key])

    bib_text = ("\n\n".join(subset_blocks) + "\n") if subset_blocks else ""
    if not abstention_items and not blocked_citations:
        atomic_write_text(out_bib, bib_text, encoding="utf-8", project_dir=project, caller="compile_bib_subset.py")

    standalone_path_str = ""
    if args.emit_standalone and not abstention_items and not blocked_citations:
        has_cjk = bool(CJK_RE.search(bib_text) or CJK_RE.search(tex_raw))
        standalone_p = out_bib.parent / "related_work_standalone.tex"
        atomic_write_text(
            standalone_p,
            _build_standalone_tex(tex_path.name, out_bib.stem, natbib=args.natbib, has_cjk=has_cjk),
            encoding="utf-8",
            project_dir=project,
            caller="compile_bib_subset.py",
        )
        standalone_path_str = str(standalone_p)

    compile_result: dict[str, object] = {"status": "not_requested"}
    if args.compile_check and not abstention_items and not blocked_citations:
        compile_result = _run_sandbox_compile(tex_path, out_bib, natbib=args.natbib)

    has_error = bool(abstention_items or blocked_citations or compile_result.get("status") == "fail")
    report = {
        "project_dir": str(project),
        "tex_file": str(tex_path),
        "output_bib": str(out_bib),
        "standalone_tex": standalone_path_str,
        "status": "fail" if has_error else "pass",
        "cited_keys_count": len(cited_ordered),
        "emitted_bib_entries": len(subset_blocks),
        "orphan_bib_entries": 0,
        "cited_keys": cited_ordered,
        "abstention_items": abstention_items,
        "blocked_citations": blocked_citations,
        "compile_check": compile_result,
    }
    atomic_write_json(rep_path, report, project_dir=project, caller="compile_bib_subset.py")
    record_verification_tool(rw_dir / "rw_metadata.json", "compile_bib_subset.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if has_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
