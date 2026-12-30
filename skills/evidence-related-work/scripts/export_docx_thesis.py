#!/usr/bin/env python3
"""Optional Layer-1 Pandoc + 100% stdlib OOXML Chinese thesis .docx exporter (dual fonts, 2-char indent, 3-line tables, OMML)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.bus_schema import record_verification_tool  # noqa: E402
from evidence_core.docx_ooxml import (  # noqa: E402
    export_markdown_to_thesis_docx,
    postprocess_docx_bytes,
    verify_docx_ooxml,
)

__all__ = ["export_markdown_to_thesis_docx", "postprocess_docx_bytes", "verify_docx_ooxml", "main"]


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--input-md", help="Input Chinese Markdown (default: <project_dir>/related_work/related_work_zh.md)")
    parser.add_argument("--output-docx", help="Output .docx path (default: <project_dir>/related_work/related_work_zh.docx)")
    parser.add_argument("--reference-doc", help="Optional university template .docx passed to Pandoc --reference-doc")
    parser.add_argument("--postprocess-only", action="store_true", help="Post-process existing --output-docx without invoking Pandoc")
    parser.add_argument("--verify-xml", action="store_true", help="Run stdlib OOXML structural verification on output .docx")
    parser.add_argument("--require-pandoc", action="store_true", help="Fail with exit code 1 if Pandoc is not installed")
    parser.add_argument("--report", help="JSON report output path (default: <project_dir>/related_work/docx_export_report.json)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    rw_dir = project / "related_work"
    in_md = Path(args.input_md).expanduser().resolve() if args.input_md else (rw_dir / "related_work_zh.md")
    out_docx = Path(args.output_docx).expanduser().resolve() if args.output_docx else (rw_dir / "related_work_zh.docx")
    rep_path = Path(args.report).expanduser().resolve() if args.report else (rw_dir / "docx_export_report.json")
    ref_doc = Path(args.reference_doc).expanduser().resolve() if args.reference_doc else None

    rc, report = export_markdown_to_thesis_docx(
        project,
        in_md=in_md,
        out_docx=out_docx,
        rep_path=rep_path,
        reference_doc=ref_doc,
        postprocess_only=args.postprocess_only,
        verify_xml=args.verify_xml,
        require_pandoc=args.require_pandoc,
        caller="export_docx_thesis.py",
    )
    if rc == 0 and report.get("status") == "pass":
        record_verification_tool(rw_dir / "rw_metadata.json", "export_docx_thesis.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
