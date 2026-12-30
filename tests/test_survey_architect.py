"""Functional and mutation tests for skills/evidence-survey-architect and 4-stage audit_gate."""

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
SV_SCRIPTS = REPO_ROOT / "skills" / "evidence-survey-architect" / "scripts"
SHOWCASE_DIR = REPO_ROOT / "examples" / "showcase" / "toy_arxiv_rag_dg"

for _p in (str(SV_SCRIPTS / "_vendor"), str(SV_SCRIPTS), str(REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import sha256_file  # noqa: E402
from evidence_core.docx_ooxml import postprocess_docx_bytes, verify_docx_ooxml  # noqa: E402


def _load_mod(alias: str, path: Path):
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


audit_gate_mod = _load_mod("sv_test_audit_gate", REPO_ROOT / "tools" / "audit_gate.py")
init_survey = _load_mod("sv_test_init", SV_SCRIPTS / "init_survey.py")
check_tax = _load_mod("sv_test_tax", SV_SCRIPTS / "check_taxonomy_coverage.py")
check_not = _load_mod("sv_test_not", SV_SCRIPTS / "check_notation_drift.py")
sv_gate = _load_mod("sv_test_gate", SV_SCRIPTS / "gate.py")
compile_table = _load_mod("sv_test_table", SV_SCRIPTS / "compile_master_table.py")
survey_lint = _load_mod("sv_test_lint", SV_SCRIPTS / "survey_lint.py")


class SurveyArchitectSkillTests(unittest.TestCase):
    def _clone_showcase(self, tmpdir: str, *, keep_survey: bool = True) -> Path:
        dst = Path(tmpdir) / "proj"
        shutil.copytree(SHOWCASE_DIR, dst)
        if not keep_survey and (dst / "survey").exists():
            shutil.rmtree(dst / "survey")
        if not keep_survey:
            prep = dst / ".evidence_state" / "gate_prep_survey_architecture.json"
            if prep.exists():
                prep.unlink()
        return dst

    def test_init_survey_preserves_upstream_and_sibling_stages_untouched(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sv_init_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_survey=False)
            before = {
                str(p.relative_to(proj)): sha256_file(p)
                for p in [
                    *proj.glob("*.csv"),
                    proj / "metadata.json",
                    proj / "exp_plan" / "gates" / "exp_gate1.approval.json",
                    proj / "related_work" / "gates" / "rw_outline.approval.json",
                ]
                if p.is_file()
            }
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_survey.main([str(proj), "--mode", "both", "--ai-model", "test-agent"])
            self.assertEqual(rc, 0, buf.getvalue())
            out = json.loads(buf.getvalue())
            self.assertEqual(out["keep_studies_count"], 4)
            self.assertEqual(out["primary_leaves_seeded"], 2)
            for rel, digest in before.items():
                self.assertEqual(sha256_file(proj / rel), digest, f"Mutated read-only file: {rel}")

    def test_taxonomy_coverage_catches_cycles_unmapped_duplicates_and_non_keep_orphans(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sv_tax_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_survey=True)
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                self.assertEqual(check_tax.main([str(proj), "--strict"]), 0)

            # 1. Drop R04 (unmapped) + duplicate R01 + add non-keep R05 (excluded in showcase screening.csv)
            map_p = proj / "survey" / "paper_taxonomy_map.csv"
            orig_bytes = map_p.read_bytes()
            with map_p.open("r", encoding="utf-8-sig", newline="") as rf:
                rows = list(csv.DictReader(rf))
            bad_rows = [rows[0], rows[1], rows[2], dict(rows[0])]
            orphan_row = dict(rows[0])
            orphan_row["record_id"] = "R05"
            bad_rows.append(orphan_row)
            with map_p.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(bad_rows)

            buf_bad = io.StringIO()
            with redirect_stdout(buf_bad):
                rc_bad = check_tax.main([str(proj), "--strict"])
            self.assertEqual(rc_bad, 1)
            rep_bad = json.loads(buf_bad.getvalue())
            self.assertIn("R04", rep_bad["unmapped_keep_ids"])
            self.assertIn("R01", rep_bad["duplicate_primary_ids"])
            self.assertIn("R05", rep_bad["orphan_non_keep_ids"])
            map_p.write_bytes(orig_bytes)

            # 2. Inject a parent cycle into taxonomy_dag.json -> blocked
            dag_p = proj / "survey" / "taxonomy_dag.json"
            dag = json.loads(dag_p.read_text(encoding="utf-8"))
            dag["primary_axis"]["nodes"][1]["parent_id"] = "L01"  # B01 -> L01 -> B01 cycle!
            dag_p.write_text(json.dumps(dag, indent=2), encoding="utf-8")
            buf_cyc = io.StringIO()
            with redirect_stdout(buf_cyc):
                self.assertEqual(check_tax.main([str(proj), "--strict"]), 1)
            self.assertIn("Cycle", buf_cyc.getvalue())

    def test_notation_drift_catches_inline_redefinition_forbidden_raw_and_use_before_definition(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sv_not_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_survey=True)
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                self.assertEqual(check_not.main([str(proj), "--emit-tex", "--scan-drafts", "--strict"]), 0)

            tex_p = proj / "survey" / "survey.tex"
            orig_tex = tex_p.read_text(encoding="utf-8")
            # Section 1 uses \RankCorr (which has introduced_in_section=2), redefines macro inline, and uses forbidden \mathrm{ECE_raw}
            drifted = orig_tex.replace(
                r"\section{Scope and Multi-Axis Taxonomy}",
                "\\section{Scope and Multi-Axis Taxonomy}\n\\newcommand{\\MyTemp}{x}\nEarly $\\RankCorr$ and $\\mathrm{ECE_raw}$.",
            )
            tex_p.write_text(drifted, encoding="utf-8")
            buf_dr = io.StringIO()
            with redirect_stdout(buf_dr):
                rc_dr = check_not.main([str(proj), "--scan-drafts", "--strict"])
            self.assertEqual(rc_dr, 1)
            rep_dr = json.loads(buf_dr.getvalue())
            types = {f["type"] for f in rep_dr["drift_findings"]}
            self.assertIn("inline_redefinition", types)
            self.assertIn("use_before_definition", types)
            self.assertIn("raw_symbol_drift", types)

    def test_master_longtable_escaping_retraction_block_and_4stage_tamper_lock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sv_tbl_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_survey=True)

            # 1. Special character escaping outside math spans
            escaped = compile_table.escape_latex_preserving_math("Acc 95% & R_1 #2 with $E_R > 90^\\circ$ ok")
            self.assertIn(r"95\%", escaped)
            self.assertIn(r"\&", escaped)
            self.assertIn(r"R\_\allowbreak{}1", escaped)
            self.assertIn(r"\#2", escaped)
            self.assertIn(r"$E_R > 90^\circ$", escaped)

            buf_c = io.StringIO()
            with redirect_stdout(buf_c):
                self.assertEqual(compile_table.main([str(proj), "--emit-standalone"]), 0)
            self.assertTrue((proj / "survey" / "survey_standalone.tex").is_file())
            lt_txt = (proj / "survey" / "master_comparison_table.tex").read_text(encoding="utf-8")
            self.assertIn(r"\begin{longtable}", lt_txt)
            self.assertIn(r"\endfirsthead", lt_txt)
            self.assertIn(r"\endhead", lt_txt)

            # 2. Fabricated metric in survey.tex caught by survey_lint.py --strict
            sv_tex = proj / "survey" / "survey.tex"
            orig_sv = sv_tex.read_text(encoding="utf-8")
            sv_tex.write_text(orig_sv + "\nGreedy soup reached 97.33\\% accuracy~\\cite{Wortsman2022ModelSoups}.\n", encoding="utf-8")
            buf_ug = io.StringIO()
            with redirect_stdout(buf_ug):
                self.assertEqual(survey_lint.main([str(proj), "--mode", "latex-survey", "--strict"]), 1)
            self.assertIn("97.33%", buf_ug.getvalue())
            sv_tex.write_text(orig_sv, encoding="utf-8")

            # 3. 1-byte tamper in upstream evidence_table.csv fails closed across 4-stage audit_gate.py
            ev_p = proj / "evidence_table.csv"
            ev_p.write_bytes(ev_p.read_bytes() + b" ")
            buf_ag = io.StringIO()
            with redirect_stdout(buf_ag):
                self.assertEqual(audit_gate_mod.main([str(proj), "--target", "all", "--strict"]), 1)
            rep_ag = json.loads(buf_ag.getvalue())
            self.assertEqual(len(rep_ag["summary"]["stages_audited"]), 4)

    def test_gate_cooldown_and_shared_docx_ooxml_verification_in_survey_lint(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sv_gate_") as tmpdir:
            proj = self._clone_showcase(tmpdir, keep_survey=True)

            # Cooldown block (< 15s)
            with mock.patch("evidence_core.gate_lock.time.time", return_value=4_000_000.0):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(sv_gate.main([str(proj), "--action", "prepare", "--gate", "survey_architecture"]), 0)
            with mock.patch("evidence_core.gate_lock.time.time", return_value=4_000_004.0):
                buf_cd = io.StringIO()
                with redirect_stdout(buf_cd):
                    rc_cd = sv_gate.main(
                        [
                            str(proj), "--action", "approve", "--gate", "survey_architecture",
                            "--choice", "APPROVE_ARCHITECTURE", "--confirm-phrase", "SV-TEST-LOCK",
                            "--human-note", "Testing <15s cooldown block on survey_architecture gate",
                        ]
                    )
                self.assertEqual(rc_cd, 2)

            # Re-clone clean showcase and verify stdlib OOXML audit on survey_zh.docx
            proj2 = Path(tmpdir) / "proj2"
            shutil.copytree(SHOWCASE_DIR, proj2)
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body>'
                "<w:p><w:r><w:t>系统综述正文测试段落 [1]</w:t></w:r><m:oMath><m:r><m:t>\\rho</m:t></m:r></m:oMath></w:p>"
                "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>列A</w:t></w:r></w:p></w:tc></w:tr>"
                "<w:tr><w:tc><w:p><w:r><w:t>值1</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
                "</w:body></w:document>"
            ).encode("utf-8")
            raw_buf = io.BytesIO()
            with zipfile.ZipFile(raw_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
            processed, _ = postprocess_docx_bytes(raw_buf.getvalue())
            docx_p = proj2 / "survey" / "survey_zh.docx"
            docx_p.write_bytes(processed)
            self.assertEqual(verify_docx_ooxml(docx_p)["status"], "pass")

            buf_lint = io.StringIO()
            with redirect_stdout(buf_lint):
                self.assertEqual(survey_lint.main([str(proj2), "--mode", "both", "--verify-xml", "--blind-audit", "--strict"]), 0)

    def test_latex_cell_escaping_and_elsevier_numeric_grounding(self) -> None:
        from evidence_core.numeric_grounding import (
            extract_candidate_numbers,
            extract_numbers_from_raw_block,
        )

        # CamelCase discretionary hyphens & snake_case break points prevent narrow-column overfull boxes
        esc_cc = compile_table.escape_latex_preserving_math("2026 MetroAeroSpace & S_pose")
        self.assertIn(r"Metro\-Aero\-Space", esc_cc)
        self.assertIn(r"S\_\allowbreak{}pose", esc_cc)
        self.assertIn(r"\&", esc_cc)

        # Elsevier PDF math-decimal colon artifacts (e.g. "1:81 \x05 2:45") index cleanly on source side
        src_vals = extract_numbers_from_raw_block("real EPOS 1:81 \x05 2:45 71.66% on 6,740 frames")
        self.assertIn(1.81, src_vals)
        self.assertIn(2.45, src_vals)
        self.assertIn(71.66, src_vals)

        # Markdown LaTeX thousands separator ($6{,}740$) parses as single integer 6740.0
        cands = extract_candidate_numbers("Lightbox 为 $6{,}740$ 帧，误差 $1.81^\\circ$。")
        vals = [c.value for c in cands]
        self.assertIn(6740.0, vals)
        self.assertIn(1.81, vals)
        self.assertNotIn(740.0, vals)

        # LaTeX non-breaking tie (Appendix~D.1) and Chinese dotted appendix (附录 D.1) must not emit spurious .1
        loc_cands = extract_candidate_numbers("See Appendix~D.1 and Sec.~4.2 plus 附录 D.1 (accuracy 62.62%).")
        loc_vals = [c.value for c in loc_cands]
        self.assertEqual(loc_vals, [62.62])


if __name__ == "__main__":
    unittest.main()
