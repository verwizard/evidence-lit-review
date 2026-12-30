"""Shared Layer-1 Pandoc + 100% stdlib OOXML Chinese thesis/survey .docx exporter."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .atomic_io import atomic_write_bytes, atomic_write_json
except ImportError:  # pragma: no cover
    from atomic_io import atomic_write_bytes, atomic_write_json  # type: ignore

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

for _prefix, _uri in (
    ("w", W_NS),
    ("m", M_NS),
    ("r", R_NS),
    ("wp", WP_NS),
    ("a", A_NS),
    ("pic", PIC_NS),
    ("mc", MC_NS),
):
    ET.register_namespace(_prefix, _uri)


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _m(tag: str) -> str:
    return f"{{{M_NS}}}{tag}"


def _ensure_child(parent: ET.Element, tag: str, *, insert_first: bool = False) -> ET.Element:
    found = parent.find(tag)
    if found is not None:
        return found
    child = ET.Element(tag)
    if insert_first:
        parent.insert(0, child)
    else:
        parent.append(child)
    return child


def _set_dual_fonts(rpr: ET.Element) -> None:
    rfonts = _ensure_child(rpr, _w("rFonts"), insert_first=True)
    rfonts.set(_w("ascii"), "Times New Roman")
    rfonts.set(_w("hAnsi"), "Times New Roman")
    rfonts.set(_w("cs"), "Times New Roman")
    rfonts.set(_w("eastAsia"), "宋体")


def _apply_three_line_table(tbl: ET.Element) -> None:
    tbl_pr = _ensure_child(tbl, _w("tblPr"), insert_first=True)
    existing_borders = tbl_pr.find(_w("tblBorders"))
    if existing_borders is not None:
        tbl_pr.remove(existing_borders)
    borders = ET.SubElement(tbl_pr, _w("tblBorders"))
    for side, val, sz in (
        ("top", "single", "12"),       # 1.5 pt top rule
        ("bottom", "single", "12"),    # 1.5 pt bottom rule
        ("left", "none", "0"),
        ("right", "none", "0"),
        ("insideH", "none", "0"),
        ("insideV", "none", "0"),
    ):
        el = ET.SubElement(borders, _w(side))
        el.set(_w("val"), val)
        if sz != "0":
            el.set(_w("sz"), sz)
            el.set(_w("space"), "0")
            el.set(_w("color"), "000000")

    rows = tbl.findall(_w("tr"))
    if not rows:
        return

    header_tr = rows[0]
    tr_pr = _ensure_child(header_tr, _w("trPr"), insert_first=True)
    _ensure_child(tr_pr, _w("tblHeader"))
    for tc in header_tr.findall(_w("tc")):
        tc_pr = _ensure_child(tc, _w("tcPr"), insert_first=True)
        old_tc_b = tc_pr.find(_w("tcBorders"))
        if old_tc_b is not None:
            tc_pr.remove(old_tc_b)
        tc_b = ET.SubElement(tc_pr, _w("tcBorders"))
        bot = ET.SubElement(tc_b, _w("bottom"))
        bot.set(_w("val"), "single")
        bot.set(_w("sz"), "6")
        bot.set(_w("space"), "0")
        bot.set(_w("color"), "000000")

    for tr in rows:
        for run in tr.iter(_w("r")):
            rpr = _ensure_child(run, _w("rPr"), insert_first=True)
            _set_dual_fonts(rpr)


def _is_heading_or_special_paragraph(p: ET.Element, in_references: bool) -> bool:
    ppr = p.find(_w("pPr"))
    if ppr is not None:
        pstyle = ppr.find(_w("pStyle"))
        if pstyle is not None:
            val = (pstyle.get(_w("val")) or "").lower()
            if any(tok in val for tok in ("heading", "title", "subtitle", "caption", "code", "quote", "bib", "list")):
                return True
        if ppr.find(_w("numPr")) is not None:
            return True
    txt = "".join(t.text or "" for t in p.iter(_w("t"))).strip()
    if not txt:
        return True
    if in_references and re.match(r"^\[\d+\]\s+", txt):
        return True
    return False


def postprocess_docx_bytes(raw_docx: bytes) -> tuple[bytes, dict[str, int]]:
    """Apply dual fonts, 2-char first-line indent, and standard 3-line tables to a .docx ZIP in memory."""
    stats = {
        "paragraphs_indented": 0,
        "runs_dual_font": 0,
        "tables_three_line": 0,
        "omml_math_nodes": 0,
    }
    in_buf = io.BytesIO(raw_docx)
    out_buf = io.BytesIO()
    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                root = ET.fromstring(data)
                body = root.find(_w("body"))
                if body is not None:
                    in_references = False
                    for child in list(body):
                        if child.tag == _w("p"):
                            plain = "".join(t.text or "" for t in child.iter(_w("t"))).strip()
                            if plain in {"参考文献", "References"}:
                                in_references = True
                            if not _is_heading_or_special_paragraph(child, in_references):
                                ppr = _ensure_child(child, _w("pPr"), insert_first=True)
                                ind = _ensure_child(ppr, _w("ind"))
                                ind.set(_w("firstLineChars"), "200")
                                ind.set(_w("firstLine"), "480")
                                stats["paragraphs_indented"] += 1
                            for run in child.iter(_w("r")):
                                rpr = _ensure_child(run, _w("rPr"), insert_first=True)
                                _set_dual_fonts(rpr)
                                stats["runs_dual_font"] += 1
                        elif child.tag == _w("tbl"):
                            _apply_three_line_table(child)
                            stats["tables_three_line"] += 1
                    stats["omml_math_nodes"] = sum(1 for _ in root.iter(_m("oMath")))
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif item.filename == "word/styles.xml":
                try:
                    sroot = ET.fromstring(data)
                    doc_def = sroot.find(_w("docDefaults"))
                    if doc_def is not None:
                        rpr_def = doc_def.find(_w("rPrDefault"))
                        if rpr_def is not None:
                            rpr = _ensure_child(rpr_def, _w("rPr"))
                            _set_dual_fonts(rpr)
                    data = ET.tostring(sroot, encoding="utf-8", xml_declaration=True)
                except ET.ParseError:
                    pass
            zout.writestr(item, data)
    return out_buf.getvalue(), stats


def verify_docx_ooxml(docx_path: Path) -> dict[str, object]:
    """Stdlib-only structural OOXML audit verifying dual fonts, 2-char indent, 3-line tables, and OMML."""
    errors: list[str] = []
    if not docx_path.is_file():
        return {"status": "fail", "errors": [f"Missing .docx file: {docx_path}"]}
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return {"status": "fail", "errors": ["ZIP archive missing word/document.xml"]}
            root = ET.fromstring(zf.read("word/document.xml"))
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
        return {"status": "fail", "errors": [f"Invalid OOXML archive: {exc}"]}

    dual_font_runs = 0
    indented_paras = 0
    tables_checked = 0
    omml_nodes = sum(1 for _ in root.iter(_m("oMath")))

    for rfonts in root.iter(_w("rFonts")):
        if rfonts.get(_w("ascii")) == "Times New Roman" and rfonts.get(_w("eastAsia")) == "宋体":
            dual_font_runs += 1
    for ind in root.iter(_w("ind")):
        if ind.get(_w("firstLineChars")) == "200":
            indented_paras += 1

    if dual_font_runs == 0:
        errors.append("No dual-font (Times New Roman + 宋体) w:rFonts declarations found in word/document.xml")

    for tbl in root.iter(_w("tbl")):
        tables_checked += 1
        tbl_pr = tbl.find(_w("tblPr"))
        borders = tbl_pr.find(_w("tblBorders")) if tbl_pr is not None else None
        if borders is None:
            errors.append(f"Table #{tables_checked} missing w:tblBorders")
            continue
        top = borders.find(_w("top"))
        bot = borders.find(_w("bottom"))
        ins_v = borders.find(_w("insideV"))
        if top is None or top.get(_w("sz")) != "12" or bot is None or bot.get(_w("sz")) != "12":
            errors.append(f"Table #{tables_checked} does not enforce 1.5pt (sz=12) top/bottom three-line borders")
        if ins_v is None or ins_v.get(_w("val")) != "none":
            errors.append(f"Table #{tables_checked} does not disable vertical borders (insideV=none)")
        rows = tbl.findall(_w("tr"))
        if rows:
            tr_pr = rows[0].find(_w("trPr"))
            if tr_pr is None or tr_pr.find(_w("tblHeader")) is None:
                errors.append(f"Table #{tables_checked} header row missing w:tblHeader repeat-header tag")

    return {
        "status": "pass" if not errors else "fail",
        "dual_font_runs": dual_font_runs,
        "indented_paragraphs": indented_paras,
        "tables_verified": tables_checked,
        "omml_math_nodes": omml_nodes,
        "errors": errors,
    }


def export_markdown_to_thesis_docx(
    project: Path,
    *,
    in_md: Path,
    out_docx: Path,
    rep_path: Path | None = None,
    reference_doc: Path | None = None,
    postprocess_only: bool = False,
    verify_xml: bool = False,
    require_pandoc: bool = False,
    caller: str = "docx_ooxml",
) -> tuple[int, dict[str, object]]:
    """Run optional Pandoc conversion + stdlib OOXML post-processing and XML verification."""
    raw_docx_bytes: bytes | None = None
    pandoc_bin = shutil.which("pandoc") or ""

    if postprocess_only:
        if not out_docx.is_file():
            return 1, {"status": "error", "error": f"Missing .docx for --postprocess-only: {out_docx}"}
        raw_docx_bytes = out_docx.read_bytes()
    else:
        if not in_md.is_file():
            return 1, {"status": "error", "error": f"Missing input Markdown: {in_md}"}
        if not pandoc_bin:
            report = {
                "project_dir": str(project),
                "input_md": str(in_md),
                "output_docx": str(out_docx),
                "status": "error" if require_pandoc else "skipped_no_pandoc",
                "message": "Pandoc not found on PATH; install Pandoc for Layer-1 .docx export (Layer-0 Markdown remains ready).",
            }
            if rep_path is not None:
                atomic_write_json(rep_path, report, project_dir=project, caller=caller)
            return (1 if require_pandoc else 0), report

        with tempfile.TemporaryDirectory(prefix="ev_pandoc_") as tmpdir:
            tmp_docx = Path(tmpdir) / "raw.docx"
            cmd = [pandoc_bin, str(in_md), "-f", "markdown+tex_math_dollars+pipe_tables", "-t", "docx", "-o", str(tmp_docx)]
            if reference_doc is not None:
                cmd.extend(["--reference-doc", str(reference_doc.expanduser().resolve())])
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            if proc.returncode != 0 or not tmp_docx.is_file():
                return 1, {"status": "error", "error": f"Pandoc failed (rc={proc.returncode}): {proc.stderr.strip()}"}
            raw_docx_bytes = tmp_docx.read_bytes()

    processed_bytes, stats = postprocess_docx_bytes(raw_docx_bytes)
    docx_sha = atomic_write_bytes(out_docx, processed_bytes, project_dir=project, caller=caller)

    verify_res: dict[str, object] = {"status": "not_requested"}
    if verify_xml:
        verify_res = verify_docx_ooxml(out_docx)

    ok = verify_res.get("status") != "fail"
    report = {
        "project_dir": str(project),
        "input_md": str(in_md),
        "output_docx": str(out_docx),
        "output_sha256": docx_sha,
        "output_bytes": len(processed_bytes),
        "pandoc_used": "" if postprocess_only else pandoc_bin,
        "status": "pass" if ok else "fail",
        "postprocess_stats": stats,
        "verify_xml": verify_res,
    }
    if rep_path is not None:
        atomic_write_json(rep_path, report, project_dir=project, caller=caller)
    return (0 if ok else 1), report
