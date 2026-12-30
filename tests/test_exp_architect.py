"""Unit and mutation tests for skills/evidence-exp-architect and suite audit_gate.py."""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
EXP_SCRIPTS = REPO_ROOT / "skills" / "evidence-exp-architect" / "scripts"
SHOWCASE_DIR = REPO_ROOT / "examples" / "showcase" / "toy_arxiv_rag_dg"

for _p in (str(EXP_SCRIPTS), str(EXP_SCRIPTS / "_vendor")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bind_exp_logs  # noqa: E402
import exp_plan_lint  # noqa: E402
import gate  # noqa: E402
import init_exp_plan  # noqa: E402
import novelty_probe  # noqa: E402
from evidence_core import scholarly_api  # noqa: E402


class ExpArchitectTests(unittest.TestCase):
    def _clone_upstream_only(self, tmpdir: str) -> Path:
        proj = Path(tmpdir) / "proj"
        shutil.copytree(SHOWCASE_DIR, proj)
        if (proj / "exp_plan").exists():
            shutil.rmtree(proj / "exp_plan")
        for gp in (proj / ".evidence_state").glob("gate_prep_*.json"):
            gp.unlink()
        return proj

    def _clone_full_showcase(self, tmpdir: str) -> Path:
        proj = Path(tmpdir) / "proj_full"
        shutil.copytree(SHOWCASE_DIR, proj)
        return proj

    def test_init_exp_plan_validates_upstream_bus_and_leaves_upstream_untouched(self) -> None:
        with tempfile.TemporaryDirectory(prefix="exp_init_") as tmpdir:
            proj = self._clone_upstream_only(tmpdir)
            before_sha = (proj / "evidence_table.csv").read_bytes()

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_exp_plan.main([str(proj), "--mode", "both", "--ai-model", "unit-test-agent"])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertEqual((proj / "evidence_table.csv").read_bytes(), before_sha)
            self.assertTrue((proj / "exp_plan" / "exp_metadata.json").is_file())
            self.assertTrue((proj / "exp_plan" / "human_prior.md").is_file())

            # Re-running without --force must fail cleanly
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = init_exp_plan.main([str(proj)])
            self.assertEqual(rc2, 1)

            # Corrupt upstream metadata schema_version -> fail closed
            shutil.rmtree(proj / "exp_plan")
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            meta["schema_version"] = "2.0"
            (proj / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = init_exp_plan.main([str(proj)])
            self.assertEqual(rc3, 1)
            self.assertIn("schema_version", buf3.getvalue())

    def test_gate_blocks_unedited_prior_cooldown_bypass_stub_phrase_strict_tty_and_1byte_tamper(self) -> None:
        with tempfile.TemporaryDirectory(prefix="exp_gate_") as tmpdir:
            proj = self._clone_full_showcase(tmpdir)
            # Remove existing approval to re-test gate state machine from scratch
            app_path = proj / "exp_plan" / "gates" / "exp_gate1.approval.json"
            app_path.unlink()

            # 1. Unedited <RECORD_...> in human_prior.md blocks prepare
            orig_prior = (proj / "exp_plan" / "human_prior.md").read_text(encoding="utf-8")
            (proj / "exp_plan" / "human_prior.md").write_text("# Prior\n<RECORD_RESEARCHER_DOMAIN_INTUITION>\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_bad_prior = gate.main([str(proj), "--action", "prepare", "--gate", "exp_gate1"])
            self.assertEqual(rc_bad_prior, 2)
            (proj / "exp_plan" / "human_prior.md").write_text(orig_prior, encoding="utf-8")

            # 2. Valid prepare succeeds and emits NO secret short code
            buf_prep = io.StringIO()
            with redirect_stdout(buf_prep):
                rc_prep = gate.main([str(proj), "--action", "prepare", "--gate", "exp_gate1"])
            self.assertEqual(rc_prep, 0, buf_prep.getvalue())
            self.assertEqual(json.loads(buf_prep.getvalue())["status"], "prepared_awaiting_human")

            # 3. Immediate (<15s) same-turn approve MUST exit 2
            buf_fast = io.StringIO()
            with redirect_stdout(buf_fast):
                rc_fast = gate.main(
                    [
                        str(proj), "--action", "approve", "--gate", "exp_gate1",
                        "--choice", "H01", "--confirm-phrase", "real-custom-phrase",
                        "--gpus", "1xRTX4060Ti-16GB", "--max-days", "30",
                        "--human-note", "Researcher verified joint headroom and constraints",
                    ]
                )
            self.assertEqual(rc_fast, 2)
            self.assertIn("cooldown", buf_fast.getvalue().lower())

            # Advance clock past 15s cooldown via prep file timestamp
            prep_p = proj / ".evidence_state" / "gate_prep_exp_gate1.json"
            prep_obj = json.loads(prep_p.read_text(encoding="utf-8"))
            prep_obj["prepared_at_epoch"] = round(float(prep_obj["prepared_at_epoch"]) - 20.0, 3)
            prep_p.write_text(json.dumps(prep_obj), encoding="utf-8")

            # 4. Generic stub phrase ('ok' / 'approve') MUST exit 2
            buf_stub = io.StringIO()
            with redirect_stdout(buf_stub):
                rc_stub = gate.main(
                    [
                        str(proj), "--action", "approve", "--gate", "exp_gate1",
                        "--choice", "H01", "--confirm-phrase", "approve",
                        "--gpus", "1xRTX4060Ti-16GB", "--max-days", "30",
                        "--human-note", "Researcher verified joint headroom and constraints",
                    ]
                )
            self.assertEqual(rc_stub, 2)

            # 5. --strict-tty under non-TTY pipe MUST exit 2
            buf_tty = io.StringIO()
            with mock.patch("sys.stdin.isatty", return_value=False), redirect_stdout(buf_tty):
                rc_tty = gate.main(
                    [
                        str(proj), "--action", "approve", "--gate", "exp_gate1", "--strict-tty",
                        "--choice", "H01", "--gpus", "1xRTX4060Ti-16GB", "--max-days", "30",
                        "--human-note", "Researcher verified joint headroom and constraints",
                    ]
                )
            self.assertEqual(rc_tty, 2)

            # 6. Legitimate post-cooldown approval succeeds
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = gate.main(
                    [
                        str(proj), "--action", "approve", "--gate", "exp_gate1",
                        "--choice", "H01", "--confirm-phrase", "spacecraft-p001-go",
                        "--gpus", "1xRTX4060Ti-16GB", "--max-days", "30",
                        "--human-note", "Researcher verified joint headroom and constraints",
                    ]
                )
            self.assertEqual(rc_ok, 0, buf_ok.getvalue())
            self.assertTrue(app_path.is_file())

            # 7. Mutating 1 byte in upstream screening.csv breaks Direction Lock in exp_plan_lint.py
            sc_path = proj / "screening.csv"
            sc_bytes = sc_path.read_bytes()
            sc_path.write_bytes(sc_bytes + b" ")
            buf_lint = io.StringIO()
            with redirect_stdout(buf_lint):
                rc_lint = exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"])
            self.assertEqual(rc_lint, 1)
            self.assertIn("Direction Lock broken", buf_lint.getvalue())

    def test_novelty_probe_dual_window_openalex_fallback_and_level1_scoop_block(self) -> None:
        with tempfile.TemporaryDirectory(prefix="exp_nov_") as tmpdir:
            proj = self._clone_full_showcase(tmpdir)

            arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2611.99999v1</id>
                <published>2026-11-10T00:00:00Z</published>
                <title>Disjoint Shift-Validated Greedy Soup with Source BN Recalibration (ShiftSoup-BN)</title>
                <summary>Disjoint shift-crafted validation guiding greedy weight soup selection with post-merge source BatchNorm recalibration beats uniform SWAD+BN and single-checkpoint VA+TCV on OOD accuracy and ECE.</summary>
                <author><name>Scoop Author</name></author>
              </entry>
            </feed>"""
            openreview_json = json.dumps({"notes": []})
            crossref_json = json.dumps(
                {
                    "message": {
                        "items": [
                            {
                                "DOI": "10.1000/broad.2025.1",
                                "title": ["Unrelated Graph Kernel Paper"],
                                "container-title": ["Journal X"],
                                "published": {"date-parts": [[2025]]},
                                "author": [{"given": "Jane", "family": "Roe"}],
                            }
                        ]
                    }
                }
            )

            def fake_http(url: str, **kwargs):
                if "export.arxiv.org" in url:
                    return 200, arxiv_xml, None
                if "api2.openreview.net" in url:
                    return 200, openreview_json, None
                if "api.openalex.org" in url:
                    return 429, None, "HTTP 429 rate limit"
                if "api.crossref.org" in url:
                    return 200, crossref_json, None
                return 404, None, "not_found"

            buf_nov = io.StringIO()
            with mock.patch.object(scholarly_api, "ARXIV_MIN_INTERVAL_SEC", 0.0), mock.patch.object(
                scholarly_api, "http_get_text", side_effect=fake_http
            ), redirect_stdout(buf_nov):
                rc_nov = novelty_probe.main([str(proj), "--cutoff-date", "2026-12-25"])
            self.assertEqual(rc_nov, 0, buf_nov.getvalue())
            out = json.loads(buf_nov.getvalue())
            h01_summary = next(c for c in out["candidates"] if c["candidate_id"] == "H01")
            self.assertEqual(h01_summary["worst_external_collision_level"], 1)
            self.assertTrue(h01_summary["pivot_required"])

            # Re-prepare and verify degraded-recall warning banner appears in gate1_candidates.md
            with redirect_stdout(io.StringIO()):
                gate.main([str(proj), "--action", "prepare", "--gate", "exp_gate1"])
            brief_txt = (proj / "exp_plan" / "gate1_candidates.md").read_text(encoding="utf-8")
            self.assertIn("Degraded Live Anti-Scoop Recall", brief_txt)
            self.assertIn("## Researcher Confirmation", brief_txt)
            prep_p = proj / ".evidence_state" / "gate_prep_exp_gate1.json"
            prep_obj = json.loads(prep_p.read_text(encoding="utf-8"))
            prep_obj["prepared_at_epoch"] = round(float(prep_obj["prepared_at_epoch"]) - 20.0, 3)
            prep_p.write_text(json.dumps(prep_obj), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                gate.main(
                    [
                        str(proj), "--action", "approve", "--gate", "exp_gate1",
                        "--choice", "H01", "--confirm-phrase", "force-scooped-h01",
                        "--gpus", "1xRTX4090-24GB", "--max-days", "14",
                        "--human-note", "Testing whether Level 1 scoop is caught by exp_plan_lint",
                    ]
                )
            buf_lint = io.StringIO()
            with redirect_stdout(buf_lint):
                rc_lint = exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"])
            self.assertEqual(rc_lint, 1)
            self.assertIn("Level 1 full scoop collision", buf_lint.getvalue())

    def test_anti_tweak_trap_mve_headings_and_anti_fabscore_log_binding(self) -> None:
        with tempfile.TemporaryDirectory(prefix="exp_fab_") as tmpdir:
            proj = self._clone_full_showcase(tmpdir)

            # 1. Unlogged hand-typed observed_value in ablation_matrix.csv -> hard FABSCORE error
            ab_path = proj / "exp_plan" / "ablation_matrix.csv"
            with ab_path.open("r", encoding="utf-8-sig", newline="") as f_in:
                rows = list(csv.DictReader(f_in))
            rows[0]["observed_value"] = "64.80%"
            with ab_path.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)

            buf_fab = io.StringIO()
            with redirect_stdout(buf_fab):
                rc_fab = exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"])
            self.assertEqual(rc_fab, 1)
            self.assertIn("FABSCORE violation", buf_fab.getvalue())

            # 2. Bind real JSON run receipt via bind_exp_logs.py -> passes both --verify-only and exp_plan_lint --strict
            run_dir = proj / "exp_plan" / "runs"
            run_dir.mkdir(parents=True, exist_ok=True)
            log_file = run_dir / "officehome_mve.json"
            log_file.write_text(json.dumps({"AB01": {"acc": "60.51%"}, "AB05": {"acc": "63.44%"}}), encoding="utf-8")
            map_file = run_dir / "map.json"
            map_file.write_text(json.dumps({"AB01": "AB01.acc", "AB05": "AB05.acc"}), encoding="utf-8")

            md_table = proj / "exp_plan" / "results_table.md"
            tex_table = proj / "exp_plan" / "results_table.tex"
            buf_bind = io.StringIO()
            with redirect_stdout(buf_bind):
                rc_bind = bind_exp_logs.main(
                    [
                        str(proj),
                        "--log-file", str(log_file),
                        "--mapping-json", str(map_file),
                        "--render-md", str(md_table),
                        "--render-latex", str(tex_table),
                    ]
                )
            self.assertEqual(rc_bind, 0, buf_bind.getvalue())
            self.assertTrue(md_table.is_file())
            self.assertTrue(tex_table.is_file())

            buf_ver = io.StringIO()
            with redirect_stdout(buf_ver):
                self.assertEqual(bind_exp_logs.main([str(proj), "--verify-only"]), 0)

            buf_clean = io.StringIO()
            with redirect_stdout(buf_clean):
                self.assertEqual(exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"]), 0, buf_clean.getvalue())

            # 3. Tamper with log_file after binding -> both --verify-only and exp_plan_lint fail closed!
            log_file.write_text(json.dumps({"AB01": {"acc": "60.51%"}, "AB05": {"acc": "99.99%"}}), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bind_exp_logs.main([str(proj), "--verify-only"]), 1)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"]), 1)

            # 4. Tweak-Trap intervention check
            cands = json.loads((proj / "exp_plan" / "candidates.json").read_text(encoding="utf-8"))
            cands[0]["code_or_math_anchor"]["intervention"] = "tune learning rate"
            (proj / "exp_plan" / "candidates.json").write_text(json.dumps(cands), encoding="utf-8")
            buf_tw = io.StringIO()
            with redirect_stdout(buf_tw):
                rc_tw = exp_plan_lint.main([str(proj), "--mode", "latex-paper", "--strict"])
            self.assertEqual(rc_tw, 1)
            self.assertIn("Tweak-Trap", buf_tw.getvalue())

    def test_gate1_brief_sorts_worst_external_collision_first_across_claims(self) -> None:
        brief = gate._render_gate1_brief(
            candidates=[
                {
                    "candidate_id": "H01",
                    "title": "Test Hypothesis",
                    "orthogonality_level": "L1_selection_or_diagnostic",
                    "new_mechanism_class": "diagnostic_or_selection_criterion",
                    "core_hypothesis": "Core claim",
                    "empirical_anchors": [],
                    "code_or_math_anchor": {},
                    "mve_48h_sketch": "MVE",
                    "estimated_gpu_hours": "10 GPUh",
                    "primary_risk": "None",
                }
            ],
            novelty={
                "candidates": [
                    {
                        "candidate_id": "H01",
                        "claimnov_novelty_score": 0.80,
                        "worst_external_collision_level": 2,
                        "pivot_required": True,
                        "claims": [
                            {
                                "matched_hits": [
                                    {"in_upstream_corpus": False, "collision_level_1_to_5": 5, "entailment_score": 0.0, "window": "recent_0_6m", "origin_source": "arXiv", "title": "Distant A", "year": "2026"},
                                    {"in_upstream_corpus": False, "collision_level_1_to_5": 4, "entailment_score": 0.25, "window": "recent_0_6m", "origin_source": "arXiv", "title": "Distant B", "year": "2026"},
                                    {"in_upstream_corpus": False, "collision_level_1_to_5": 4, "entailment_score": 0.25, "window": "recent_0_6m", "origin_source": "arXiv", "title": "Distant C", "year": "2026"},
                                ]
                            },
                            {
                                "matched_hits": [
                                    {"in_upstream_corpus": False, "collision_level_1_to_5": 2, "entailment_score": 0.75, "window": "broad_6_24m", "origin_source": "OpenAlex", "title": "Close Neighbor Hit", "year": "2025"},
                                ]
                            },
                        ],
                    }
                ]
            },
        )
        self.assertIn("no training or GPU code is executed", brief)
        self.assertIn("Level 2 [broad_6_24m/OpenAlex]: *Close Neighbor Hit* (2025)", brief)


if __name__ == "__main__":
    unittest.main()
