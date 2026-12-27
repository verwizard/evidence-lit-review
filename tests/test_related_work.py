"""Functional and mutation tests for skills/evidence-related-work and 3-stage audit_gate."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
RW_SCRIPTS = REPO_ROOT / "skills" / "evidence-related-work" / "scripts"
SHOWCASE_DIR = REPO_ROOT / "examples" / "showcase" / "toy_arxiv_rag_dg"

for _p in (str(RW_SCRIPTS / "_vendor"), str(RW_SCRIPTS), str(REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audit_gate  # noqa: E402
import compile_bib_subset  # noqa: E402
import export_docx_thesis  # noqa: E402
import init_related_work  # noqa: E402
import related_work_lint  # noqa: E402
from evidence_core.atomic_io import sha256_file  # noqa: E402


def _load_rw_gate():
    spec = importlib.util.spec_from_file_location("rw_gate_isolated", RW_SCRIPTS / "gate.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw_gate = _load_rw_gate()


def _make_minimal_docx(path: Path) -> None:
    """Create a minimal valid OOXML .docx ZIP with paragraphs, a table, and an OMML m:oMath node."""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        "<w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>国内外研究现状</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>纯源域方法在跨域任务中表现出明显差异 [1]，且公式推导如下：</w:t></w:r>'
        "<m:oMath><m:r><m:t>E_R</m:t></m:r></m:oMath></w:p>"
        "<w:tbl>"
        "<w:tr><w:tc><w:p><w:r><w:t>方法</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>指标</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>VA+TCV [3]</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>98.2%</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>参考文献</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>[1] Wortsman M, et al. Model soups[C/OL]. ICML, 2022.</w:t></w:r></w:p>'
        "</w:body></w:document>"
    ).encode("utf-8")
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:docDefaults><w:rPrDefault><w:rPr/></w:rPrDefault></w:docDefaults>"
        "</w:styles>"
    ).encode("utf-8")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    ).encode("utf-8")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/styles.xml", styles_xml)


class RelatedWorkSkillTests(unittest.TestCase):
    def _clone_showcase(self, tmpdir: str, *, keep_rw: bool = True) -> Path:
        dst = Path(tmpdir) / "proj"
        shutil.copytree(SHOWCASE_DIR, dst)
        if not keep_rw and (dst / "related_work").exists():
            shutil.rmtree(dst / "related_work")
        if not keep_rw:
            prep_rw = dst / ".evidence_state" / "gate_prep_rw_outline.json"
            if prep_rw.exists():
                prep_rw.unlink()
        return dst

    def test_init_bridges_exp_plan_and_keeps_upstream_and_exp_plan_untouched(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rw_init_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_rw=False)
            before_hashes = {
                str(p.relative_to(proj)): sha256_file(p)
                for p in [*proj.glob("*.csv"), proj / "metadata.json", proj / "exp_plan" / "gates" / "exp_gate1.approval.json"]
                if p.is_file()
            }
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_related_work.main([str(proj), "--mode", "both", "--ai-model", "test-agent"])
            self.assertEqual(rc, 0, buf.getvalue())
            out = json.loads(buf.getvalue())
            self.assertTrue(out["exp_plan_bridged"])
            self.assertEqual(out["locked_choice"], "H01")
            brief = (proj / "related_work" / "our_method_brief.md").read_text(encoding="utf-8")
            self.assertIn("Auto-Bridged from `exp_plan/`", brief)
            self.assertIn("H01", brief)
            for rel, digest in before_hashes.items():
                self.assertEqual(sha256_file(proj / rel), digest, f"Upstream/exp_plan mutated: {rel}")

    def test_unused_chunk_anti_strawman_trap_blocks_under_strict_until_bounded(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rw_straw_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_rw=True)
            # Inject an uncited Appendix section into R03.full.md that explicitly addresses calibration & shift robustness
            r03_full = proj / "_fulltext_cache" / "R03.full.md"
            orig_r03 = r03_full.read_text(encoding="utf-8")
            r03_full.write_text(
                orig_r03
                + "\n## Appendix C: Calibration and Radiometric Shift Robustness Analysis\n\n"
                + "We explicitly address post-hoc calibration and radiometric shift robustness via temperature scaling "
                + "and subgroup validation ablations, mitigating miscalibration across severe shift cohorts.\n",
                encoding="utf-8",
            )

            # Mutate positioning_matrix.csv row to make a strawman critique ignoring Appendix C without bounding it
            pos_path = proj / "related_work" / "positioning_matrix.csv"
            with pos_path.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            rows[0]["target_refs"] = "[3]"
            rows[0]["record_ids"] = "R03"
            rows[0]["structural_limitation_or_niche"] = (
                "Fails to analyze calibration and radiometric shift robustness or subgroup validation ablations."
            )
            rows[0]["evidence_locators"] = "Sec. 4.1 Table 1, p. 5"
            rows[0]["unused_chunk_check"] = "clear"
            rows[0]["acknowledged_boundary"] = ""
            with pos_path.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)

            buf_scan = io.StringIO()
            with redirect_stdout(buf_scan):
                rc_scan = related_work_lint.main([str(proj), "--scan-unused-only", "--strict"])
            self.assertEqual(rc_scan, 1, "Strict anti-strawman scan must fail on unacknowledged uncited Appendix C")
            rep = json.loads(buf_scan.getvalue())
            self.assertGreaterEqual(rep["summary"]["unacknowledged_contradiction_risks"], 1)
            self.assertTrue(any("Appendix C" in f["uncited_section_heading"] for f in rep["findings"]))

            # Now honestly bound the scope in positioning_matrix.csv -> scan passes!
            rows[0]["unused_chunk_check"] = "verified_bounded"
            rows[0]["acknowledged_boundary"] = (
                "Appendix C evaluates post-hoc temperature scaling on classification, not continuous pose regression."
            )
            with pos_path.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)

            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = related_work_lint.main([str(proj), "--scan-unused-only", "--strict"])
            self.assertEqual(rc_ok, 0, buf_ok.getvalue())
            rep_ok = json.loads(buf_ok.getvalue())
            self.assertEqual(rep_ok["summary"]["unacknowledged_contradiction_risks"], 0)
            self.assertGreaterEqual(rep_ok["summary"]["resolved_bounded"], 1)

    def test_compile_bib_subset_blocks_orphans_retracted_and_unresolved_keys(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rw_bib_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_rw=True)
            tex_p = proj / "related_work" / "related_work.tex"
            orig_tex = tex_p.read_text(encoding="utf-8")

            # 1. Clean compile with --emit-standalone produces exact zero-orphan subset
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = compile_bib_subset.main([str(proj), "--emit-standalone"])
            self.assertEqual(rc_ok, 0, buf_ok.getvalue())
            self.assertTrue((proj / "related_work" / "related_work_standalone.tex").is_file())

            # 2. Inject unresolved/ambiguous key -> CiteAnchor abstention exits 1
            tex_p.write_text(orig_tex + "\nExtra sentence citing \\cite{NonExistent2099Fake}.\n", encoding="utf-8")
            buf_bad = io.StringIO()
            with redirect_stdout(buf_bad):
                rc_bad = compile_bib_subset.main([str(proj)])
            self.assertEqual(rc_bad, 1)
            self.assertIn("NonExistent2099Fake", buf_bad.getvalue())

            # 3. Restore clean tex, inject retracted flag in citation_verification_report.json -> blocked
            tex_p.write_text(orig_tex, encoding="utf-8")
            (proj / "citation_verification_report.json").write_text(
                json.dumps({"records": [{"record_id": "R01", "status": "retracted", "is_retracted": True}]}),
                encoding="utf-8",
            )
            buf_ret = io.StringIO()
            with redirect_stdout(buf_ret):
                rc_ret = compile_bib_subset.main([str(proj)])
            self.assertEqual(rc_ret, 1)
            self.assertIn("retracted", buf_ret.getvalue())

    def test_lint_catches_laundry_list_missing_move3_fabricated_latex_number_and_1byte_tamper(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rw_mut_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_rw=True)
            tex_p = proj / "related_work" / "related_work.tex"
            orig_tex = tex_p.read_text(encoding="utf-8")

            # 1. Inject laundry-list paragraph (3 consecutive single-author leads) + fabricated metric 99.41%
            mutated = (
                orig_tex
                + "\n\\subsection{Synthetic Laundry List}\n"
                + "Wortsman et al. \\cite{Wortsman2022ModelSoups} proposed greedy model soups reaching 99.41\\% accuracy. "
                + "Rame et al. \\cite{Rame2022DiWA} introduced diverse weight averaging. "
                + "Liu et al. \\cite{Liu2026ReliabilitySelect} evaluated reliability checkpoint selection.\n"
            )
            tex_p.write_text(mutated, encoding="utf-8")
            buf_mut = io.StringIO()
            with redirect_stdout(buf_mut):
                rc_mut = related_work_lint.main([str(proj), "--mode", "latex-paper", "--strict"])
            self.assertEqual(rc_mut, 1)
            rep_mut = json.loads(buf_mut.getvalue())
            msgs = " | ".join(i["message"] for i in rep_mut["issues"])
            self.assertIn("laundry-list", msgs)
            self.assertIn("Move-3", msgs)
            self.assertIn("99.41%", msgs)

            # 2. Restore tex, tamper 1 byte in upstream screening.csv -> Direction Lock fails closed in both lint and audit_gate
            tex_p.write_text(orig_tex, encoding="utf-8")
            sc_p = proj / "screening.csv"
            sc_p.write_bytes(sc_p.read_bytes() + b" ")
            buf_tamp = io.StringIO()
            with redirect_stdout(buf_tamp):
                rc_tamp = related_work_lint.main([str(proj), "--mode", "both", "--strict"])
            self.assertEqual(rc_tamp, 1)
            self.assertIn("Direction Lock broken", buf_tamp.getvalue())

            buf_ag = io.StringIO()
            with redirect_stdout(buf_ag):
                rc_ag = audit_gate.main([str(proj), "--target", "all", "--strict"])
            self.assertEqual(rc_ag, 1)

    def test_gate_cooldown_stub_phrase_and_stdlib_ooxml_three_line_table_verifier(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rw_docx_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_rw=True)

            # 1. Cooldown & stub phrase check on rw_outline gate
            with mock.patch("evidence_core.gate_lock.time.time", return_value=2_000_000.0):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(rw_gate.main([str(proj), "--action", "prepare", "--gate", "rw_outline"]), 0)
            with mock.patch("evidence_core.gate_lock.time.time", return_value=2_000_005.0):
                buf_cd = io.StringIO()
                with redirect_stdout(buf_cd):
                    rc_cd = rw_gate.main(
                        [
                            str(proj), "--action", "approve", "--gate", "rw_outline",
                            "--choice", "APPROVE_OUTLINE", "--confirm-phrase", "LOCK-RW-TEST",
                            "--human-note", "Testing cooldown block within 5 seconds of prepare",
                        ]
                    )
                self.assertEqual(rc_cd, 2)
                self.assertIn("cooldown", buf_cd.getvalue().lower())

            # 2. Pure stdlib OOXML post-processing + --verify-xml (works without Pandoc on any CI runner)
            docx_p = proj / "related_work" / "related_work_zh.docx"
            _make_minimal_docx(docx_p)
            buf_dx = io.StringIO()
            with redirect_stdout(buf_dx):
                rc_dx = export_docx_thesis.main([str(proj), "--postprocess-only", "--verify-xml"])
            self.assertEqual(rc_dx, 0, buf_dx.getvalue())
            rep_dx = json.loads(buf_dx.getvalue())
            self.assertEqual(rep_dx["status"], "pass")
            self.assertEqual(rep_dx["verify_xml"]["status"], "pass")
            self.assertGreaterEqual(rep_dx["verify_xml"]["dual_font_runs"], 4)
            self.assertGreaterEqual(rep_dx["verify_xml"]["indented_paragraphs"], 1)
            self.assertEqual(rep_dx["verify_xml"]["tables_verified"], 1)
            self.assertEqual(rep_dx["verify_xml"]["omml_math_nodes"], 1)

    def test_move3_closure_ignores_trailing_tables_and_locator_ranges_expand(self) -> None:
        zh_md = (
            "### 1. 源域选模方法\n\n"
            "已有方法依赖离散分类基准 [1]。相比之下，本课题框架适配连续位姿回归。\n\n"
            "| 路线 | 优势 | 局限 |\n"
            "|---|---|---|\n"
            + "".join(f"| 行{i} | 较长描述文本用于超过五百字符边界测试 | 对比项{i} |\n" for i in range(1, 20))
            + "\n## 参考文献\n\n[1] Ref.\n"
        )
        self.assertEqual(related_work_lint._check_move3_subsection_closures(zh_md, is_latex=False), [])

        tex_doc = (
            "\\subsection{Source Selection}\n"
            "Unlike prior classifiers, our framework enforces continuous pose gating.\n"
            "\\begin{table}[t]\n"
            + ("A & B \\\\\n" * 40)
            + "\\end{table}\n"
        )
        self.assertEqual(related_work_lint._check_move3_subsection_closures(tex_doc, is_latex=True), [])

        toks = related_work_lint._extract_cited_section_tokens("Sec. 4.3-4.6 & Sec. 5.4 Limitations Tables 5-9")
        for expected in ("4.3", "4.4", "4.5", "4.6", "5.4", "limitations", "5", "7", "9"):
            self.assertIn(expected, toks)


if __name__ == "__main__":
    unittest.main()
