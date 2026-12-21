from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from scripts import verify_citations
from scripts.schema import CSV_SCHEMAS, OPTIONAL_FILES
from scripts.review_lint import refs_in, scan_citations


def write_csv(project: Path, filename: str, rows: list[dict[str, object]]) -> None:
    path = project / filename
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_SCHEMAS[filename])
        writer.writeheader()
        writer.writerows(rows)


def empty_row(filename: str) -> dict[str, object]:
    return {field: "" for field in CSV_SCHEMAS[filename]}


def create_fixture(
    project: Path,
    *,
    evidence_strength: str = "strong",
    evidence_checked: str = "Full fixture source checked.",
    include_evidence: bool = True,
    include_reference_map: bool = True,
    include_bibliometrics: bool = True,
    draft: str = "# Fixture review\n",
    metadata_overrides: dict[str, object] | None = None,
) -> None:
    project.mkdir(parents=True, exist_ok=True)

    screening = empty_row("screening.csv")
    screening.update(
        {
            "record_id": "R01",
            "study_id": "S01",
            "title": "Fixture study",
            "authors": "Fixture author",
            "year": "2026",
            "venue": "Fixture venue",
            "document_type": "journal paper",
            "candidate_source": "fixture",
            "retrieval_date": "2026-01-01",
            "pass_a_decision": "keep",
            "pass_b_decision": "keep",
            "final_decision": "keep",
        }
    )
    write_csv(project, "screening.csv", [screening])

    if include_evidence:
        evidence = empty_row("evidence_table.csv")
        evidence.update(
            {
                "record_id": "R01",
                "study_id": "S01",
                "ref_no": "[1]",
                "cite_key": "Fixture2026",
                "title": "Fixture study",
                "authors": "Fixture author",
                "year": "2026",
                "venue": "Fixture venue",
                "technical_route": "fixture route",
                "evidence_strength": evidence_strength,
                "evidence_checked": evidence_checked,
                "evidence_locator": "Sec. 3, Table 1, p. 4",
                "methodological_quality": "moderate",
            }
        )
        write_csv(project, "evidence_table.csv", [evidence])
    else:
        write_csv(project, "evidence_table.csv", [])

    if include_reference_map:
        reference = empty_row("reference_map.csv")
        reference.update(
            {
                "ref_no": "[1]",
                "record_id": "R01",
                "study_id": "S01",
                "cite_key": "Fixture2026",
                "title": "Fixture study",
                "authors": "Fixture author",
                "year": "2026",
                "venue": "Fixture venue",
                "version_relation": "independent",
                "evidence_strength": evidence_strength,
                "methodological_quality": "moderate",
            }
        )
        write_csv(project, "reference_map.csv", [reference])
    else:
        write_csv(project, "reference_map.csv", [])

    for filename in CSV_SCHEMAS:
        if filename in {"screening.csv", "evidence_table.csv", "reference_map.csv"}:
            continue
        if filename in OPTIONAL_FILES and not include_bibliometrics:
            continue
        if filename == "search_log.csv":
            search = empty_row(filename)
            search.update(
                {
                    "search_id": "Q01",
                    "search_mode": "targeted",
                    "source": "fixture",
                    "query_or_seed": "fixture query",
                    "search_date": "2026-01-01",
                    "start_year": "2026",
                    "end_year": "2026",
                    "stopping_rule_note": "fixture stop",
                }
            )
            write_csv(project, filename, [search])
        else:
            write_csv(project, filename, [])

    metadata = {
        "name": project.name,
        "topic": "Fixture topic",
        "start_year": 2026,
        "end_year": 2026,
        "cutoff_date": "2026-12-31",
        "candidate_count": 1,
        "keep_count": 1,
        "exclude_count": 0,
        "strong_count": 1 if evidence_strength == "strong" else 0,
        "partial_count": 1 if evidence_strength == "partial" else 0,
    }
    metadata.update(metadata_overrides or {})
    (project / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (project / "review_draft.md").write_text(draft, encoding="utf-8")


def run_lint(project: Path) -> tuple[int, dict]:
    report_path = project / "test_lint_report.json"
    result = subprocess.run(
        [
            sys.executable,
            str(PACKAGE_ROOT / "scripts" / "review_lint.py"),
            str(project),
            "--output",
            str(report_path),
        ],
        cwd=PACKAGE_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, json.loads(report_path.read_text(encoding="utf-8"))


@contextmanager
def temporary_directory():
    """Use a UUID directory for restricted Windows runtimes."""
    directory = PACKAGE_ROOT / f".test-tmp-{uuid.uuid4().hex}"
    directory.mkdir()
    try:
        yield str(directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


class ReviewLintTests(unittest.TestCase):
    def test_reference_ranges_expand_and_unknown_range_refs_fail(self) -> None:
        self.assertEqual(refs_in("[1]–[3], [7]"), {1, 2, 3, 7})
        self.assertEqual(refs_in("[1-3], [7]"), {1, 2, 3, 7})
        with temporary_directory() as directory:
            project = Path(directory) / "range-fixture"
            create_fixture(project, draft="# Fixture review\nClaim [1]–[3].\n")
            code, report = run_lint(project)
        self.assertEqual(code, 1)
        self.assertTrue(
            any(
                issue["file"] == "review_draft.md"
                and "unknown refs" in issue["message"]
                for issue in report["issues"]
            )
        )

    def test_partial_evidence_requires_both_labels(self) -> None:
        with temporary_directory() as directory:
            incomplete = Path(directory) / "incomplete"
            create_fixture(
                incomplete,
                evidence_strength="partial",
                evidence_checked="not_verified: fixture details were not checked.",
            )
            code_incomplete, report_incomplete = run_lint(incomplete)

            complete = Path(directory) / "complete"
            create_fixture(
                complete,
                evidence_strength="partial",
                evidence_checked=(
                    "verified: fixture abstract checked. "
                    "not_verified: full table not checked."
                ),
            )
            code_complete, report_complete = run_lint(complete)

        self.assertEqual(code_incomplete, 0)
        self.assertTrue(
            any("partial evidence should separate" in issue["message"] for issue in report_incomplete["issues"])
        )
        self.assertEqual(code_complete, 0)
        self.assertFalse(
            any("partial evidence should separate" in issue["message"] for issue in report_complete["issues"])
        )

    def test_missing_evidence_mapping_is_an_error(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "missing-evidence"
            create_fixture(project, include_evidence=False)
            code, report = run_lint(project)
        self.assertEqual(code, 1)
        self.assertTrue(any("kept records missing evidence" in issue["message"] for issue in report["issues"]))

    def test_missing_reference_mapping_is_an_error(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "missing-reference"
            create_fixture(project, include_reference_map=False)
            code, report = run_lint(project)
        self.assertEqual(code, 1)
        self.assertTrue(
            any("kept records missing reference mapping" in issue["message"] for issue in report["issues"])
        )

    def test_legacy_project_without_bibliometrics_passes(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "legacy"
            create_fixture(project, include_bibliometrics=False)
            code, report = run_lint(project)
        self.assertEqual(code, 0)
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0})

    def test_metadata_count_mismatch_is_a_warning(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "metadata-mismatch"
            create_fixture(project, metadata_overrides={"candidate_count": 2})
            code, report = run_lint(project)
        self.assertEqual(code, 0)
        self.assertTrue(
            any(
                issue["file"] == "metadata.json" and "candidate_count=2" in issue["message"]
                for issue in report["issues"]
            )
        )

    def test_metadata_zero_count_no_longer_bypasses_populated_project(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "metadata-zero-bypass"
            create_fixture(project, metadata_overrides={"candidate_count": 0, "keep_count": 0})
            code, report = run_lint(project)
        self.assertEqual(code, 0)
        self.assertTrue(
            any(
                issue["file"] == "metadata.json" and "candidate_count=0" in issue["message"]
                for issue in report["issues"]
            )
        )

    def test_citation_scanner_ignores_years_code_links_and_flags_reversed_ranges(self) -> None:
        sample = (
            "Published in [2024] and [2024–2026]; inline `x[0]` and arr[2]; "
            "link [3](https://example.com) vs valid refs [1]–[2], [4]."
        )
        self.assertEqual(refs_in(sample), {1, 2, 4})
        _, range_issues = scan_citations("Bad range [5]–[2].")
        self.assertTrue(any(sev == "error" and "reversed citation range" in msg for sev, msg in range_issues))

    def test_strong_evidence_with_abstract_only_locator_is_an_error(self) -> None:
        with temporary_directory() as directory:
            bad = Path(directory) / "strong-abstract-only"
            create_fixture(bad, evidence_strength="strong")
            ev_rows = [
                {
                    **empty_row("evidence_table.csv"),
                    "record_id": "R01",
                    "study_id": "S01",
                    "ref_no": "[1]",
                    "cite_key": "Fixture2026",
                    "title": "Fixture study",
                    "authors": "Fixture author",
                    "year": "2026",
                    "venue": "Fixture venue",
                    "technical_route": "fixture route",
                    "evidence_strength": "strong",
                    "evidence_checked": "Full official source checked.",
                    "evidence_locator": "abstract/highlights",
                    "methodological_quality": "moderate",
                }
            ]
            write_csv(bad, "evidence_table.csv", ev_rows)
            code_bad, report_bad = run_lint(bad)

            good = Path(directory) / "strong-with-pages"
            create_fixture(good, evidence_strength="strong")
            ev_rows[0]["evidence_locator"] = "abstract; pp. 12–15, Table 2"
            write_csv(good, "evidence_table.csv", ev_rows)
            code_good, _ = run_lint(good)

        self.assertEqual(code_bad, 1)
        self.assertTrue(any("marked 'strong' but evidence_locator" in i["message"] for i in report_bad["issues"]))
        self.assertEqual(code_good, 0)

    def test_placeholder_authors_and_targeted_systematic_claim_fail(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "placeholder-and-prisma"
            create_fixture(
                project,
                draft="# Review\nThis paper presents a PRISMA systematic review of the field [1].\n",
                metadata_overrides={"search_mode": "targeted"},
            )
            sc = empty_row("screening.csv")
            sc.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Fixture study",
                    "authors": "Authors listed on Elsevier official record",
                    "year": "2026",
                    "venue": "Fixture venue",
                    "document_type": "journal paper",
                    "candidate_source": "fixture",
                    "retrieval_date": "2026-01-01",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "final_decision": "keep",
                }
            )
            write_csv(project, "screening.csv", [sc])
            code, report = run_lint(project)

            negated = Path(directory) / "negated-disclaimer"
            create_fixture(
                negated,
                draft="# Review\nThis is a targeted evidence review, not a systematic review or PRISMA study [1].\n",
                metadata_overrides={"search_mode": "targeted"},
            )
            code_neg, report_neg = run_lint(negated)

        self.assertEqual(code, 1)
        self.assertTrue(any("placeholder authors" in i["message"] for i in report["issues"]))
        self.assertTrue(any("mentions systematic review / PRISMA" in i["message"] for i in report["issues"]))
        self.assertEqual(code_neg, 0)
        self.assertEqual(report_neg["summary"]["errors"], 0)

    def test_anti_boilerplate_and_previously_unchecked_matrices(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "matrix-and-boilerplate"
            create_fixture(project)
            # Corrupt conflict_matrix, evidence_matrix_by_route, claim_confidence, and coverage_audit
            conflict = empty_row("conflict_matrix.csv")
            conflict.update({"conflict_id": "H01", "evidence_for": "[99]", "comparison_validity": "partially_comparable", "confidence": "moderate"})
            write_csv(project, "conflict_matrix.csv", [conflict])

            route = empty_row("evidence_matrix_by_route.csv")
            route.update({"route_id": "T01", "technical_route": "other route", "included_refs": "[88]", "confidence": "moderate"})
            write_csv(project, "evidence_matrix_by_route.csv", [route])

            claim = empty_row("claim_registry.csv")
            claim.update(
                {
                    "claim_id": "C01",
                    "claim_type": "route",
                    "claim": "Test claim",
                    "supporting_refs": "[1]",
                    "confidence": "moderate",
                    "partial_dependency": "low",
                    "sensitivity_without_partial": "Unchanged.",
                    "evidence_locators": "See evidence_table.csv locators",
                }
            )
            write_csv(project, "claim_registry.csv", [claim])
            # Leave claim_confidence.csv empty -> out of sync error!

            cov = empty_row("coverage_audit.csv")
            cov.update(
                {
                    "dimension": "publication_year",
                    "value": "2026",
                    "n_records": "1",
                    "n_keep": "1",
                    "n_strong": "0",
                    "n_partial": "0",
                    "share_keep": "1.0",
                }
            )
            write_csv(project, "coverage_audit.csv", [cov])

            code, report = run_lint(project)

        self.assertEqual(code, 1)
        files_with_errors = {i["file"] for i in report["issues"] if i["severity"] == "error"}
        self.assertIn("conflict_matrix.csv", files_with_errors)
        self.assertIn("evidence_matrix_by_route.csv", files_with_errors)
        self.assertIn("claim_confidence.csv", files_with_errors)
        self.assertIn("coverage_audit.csv", files_with_errors)
        self.assertTrue(
            any(i["file"] == "claim_registry.csv" and "generic evidence_locators" in i["message"] for i in report["issues"])
        )

    def test_sync_derived_populates_tables_and_passes_lint_cleanly(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "sync-e2e"
            init_res = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "init_review_project.py"),
                    "--output",
                    str(project),
                    "--topic",
                    "Synthetic Calibration Topic",
                    "--start-year",
                    "2025",
                    "--end-year",
                    "2026",
                    "--cutoff-date",
                    "2026-10-01",
                ],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(init_res.returncode, 0, init_res.stderr)

            # Blank initialized project passes lint with 0 errors and 0 warnings
            blank_code, blank_report = run_lint(project)
            self.assertEqual(blank_code, 0)
            self.assertEqual(blank_report["summary"], {"errors": 0, "warnings": 0})

            # Populate 2 kept + 1 excluded studies without manual derived tables
            s1 = {
                **empty_row("screening.csv"),
                "record_id": "R01",
                "study_id": "S01",
                "title": "Graph Estimation on Synthetic Benchmarks",
                "authors": "Lin Chen; Priya Nair",
                "year": "2025",
                "venue": "CVPR",
                "document_type": "conference paper",
                "doi": "10.1000/cvpr.2025.01",
                "candidate_source": "Q01 proceedings",
                "retrieval_date": "2026-10-01",
                "version_relation": "independent",
                "pass_a_decision": "keep",
                "pass_a_reason": "Relevant empirical method.",
                "pass_b_decision": "keep",
                "screening_reason": "Full text verified.",
                "full_text_status": "full_text",
                "final_decision": "keep",
            }
            s2 = {
                **s1,
                "record_id": "R02",
                "study_id": "S02",
                "title": "Hardware Validation of Graph Estimation",
                "authors": "Marco Rossi; Hannah Weber",
                "year": "2026",
                "venue": "IJRR",
                "document_type": "journal paper",
                "doi": "10.1000/ijrr.2026.02",
                "full_text_status": "abstract_only",
            }
            s3 = {
                **s1,
                "record_id": "R03",
                "study_id": "S03",
                "title": "Unrelated Control Note",
                "authors": "Kenji Sato",
                "year": "2025",
                "venue": "arXiv",
                "document_type": "preprint",
                "doi": "",
                "pass_a_decision": "exclude",
                "pass_a_reason": "Out of scope.",
                "pass_b_decision": "not_applicable",
                "screening_reason": "",
                "full_text_status": "abstract_only",
                "final_decision": "exclude",
            }
            write_csv(project, "screening.csv", [s1, s2, s3])

            write_csv(
                project,
                "search_log.csv",
                [
                    {
                        **empty_row("search_log.csv"),
                        "search_id": "Q01",
                        "search_mode": "targeted",
                        "source": "Official venues",
                        "query_or_seed": "graph estimation",
                        "search_date": "2026-10-01",
                        "start_year": "2025",
                        "end_year": "2026",
                        "records_exported_or_added": "R01-R03",
                        "stopping_rule_note": "Route saturation.",
                    }
                ],
            )

            e1 = {
                **empty_row("evidence_table.csv"),
                "record_id": "R01",
                "study_id": "S01",
                "ref_no": "",
                "cite_key": "Chen2025",
                "title": s1["title"],
                "authors": s1["authors"],
                "year": "2025",
                "venue": "CVPR",
                "doi": s1["doi"],
                "technical_route": "graph-regularized estimation",
                "datasets": "SynthBench-10k",
                "method": "Dual-branch ResNet-34 with graph Laplacian regularization.",
                "comparators": "ResNet-34 and PointNet++",
                "outcomes": "Mean L2 error (mm), latency (ms)",
                "key_findings": "12.1 mm L2 error at 9.2 ms GPU latency.",
                "limitations": "Synthetic renders only.",
                "evidence_strength": "strong",
                "evidence_direction": "supportive",
                "evidence_checked": "Full PDF checked.",
                "evidence_locator": "Sec. 3.2, Table 2, p. 6",
                "methodological_quality": "moderate",
                "comparison_validity": "partially_comparable",
                "citable_claim": "Graph regularization lowers synthetic error over CNN baselines.",
            }
            e2 = {
                **e1,
                "record_id": "R02",
                "study_id": "S02",
                "ref_no": "",
                "cite_key": "Rossi2026",
                "title": s2["title"],
                "authors": s2["authors"],
                "year": "2026",
                "venue": "IJRR",
                "doi": s2["doi"],
                "datasets": "LabRig-Real (split not_verified)",
                "method": "Graph keypoint estimator with M-estimator.",
                "comparators": "Single-frame PnP",
                "outcomes": "Translation error (mm), convergence (%)",
                "key_findings": "14.8 mm error and 96.4% convergence on LabRig-Real.",
                "limitations": "Paywalled ablation details.",
                "evidence_strength": "partial",
                "evidence_checked": "verified: Official abstract result. not_verified: Full ablation table.",
                "evidence_locator": "Publisher abstract page",
                "methodological_quality": "high",
                "citable_claim": "Bounded abstract evidence supports hardware feasibility on LabRig-Real.",
            }
            write_csv(project, "evidence_table.csv", [e1, e2])

            write_csv(
                project,
                "evidence_matrix_by_route.csv",
                [
                    {
                        **empty_row("evidence_matrix_by_route.csv"),
                        "route_id": "T01",
                        "technical_route": "graph-regularized estimation",
                        "included_refs": "[1], [2]",
                        "shared_technical_idea": "Graph constraints on learned features.",
                        "confidence": "moderate",
                    }
                ],
            )
            write_csv(
                project,
                "claim_registry.csv",
                [
                    {
                        **empty_row("claim_registry.csv"),
                        "claim_id": "C01",
                        "claim_type": "route",
                        "claim": "Graph estimation shows synthetic and bounded hardware gains.",
                        "supporting_refs": "[1], [2]",
                        "boundary_conditions": "Unmatched benchmarks.",
                        "confidence": "moderate",
                        "partial_dependency": "medium",
                        "sensitivity_without_partial": "Removing [2] drops hardware evidence.",
                        "evidence_locators": "[1] Table 2, p. 6; [2] abstract",
                        "draft_section": "4",
                    }
                ],
            )
            write_csv(
                project,
                "bibliometrics.csv",
                [
                    {
                        **empty_row("bibliometrics.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "ref_no": "[1]",
                        "venue": "CVPR",
                        "venue_type": "conference",
                        "conference_tier": "CORE A*",
                        "bibliometric_status": "partial",
                    },
                    {
                        **empty_row("bibliometrics.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "ref_no": "[2]",
                        "venue": "IJRR",
                        "venue_type": "journal",
                        "bibliometric_status": "not_verified",
                    },
                ],
            )
            (project / "review_draft.md").write_text(
                "# Synthetic Calibration Topic\n\n"
                "This targeted evidence review (not a systematic review) synthesizes [1] and [2].\n",
                encoding="utf-8",
            )

            sync_res = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "sync_derived.py"),
                    str(project),
                    "--assign-missing-refs",
                ],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(sync_res.returncode, 0, sync_res.stderr)

            code, report = run_lint(project)
            draft_after = (project / "review_draft.md").read_text(encoding="utf-8")

        self.assertEqual(code, 0, json.dumps(report, indent=2))
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0})
        self.assertIn("## References", draft_after)
        self.assertIn("[1] Lin Chen; Priya Nair (2025).", draft_after)
        self.assertIn("[partial evidence]", draft_after)

    def test_contrasted_systematic_disclaimers_with_abbreviations_pass(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "tricky-negations"
            create_fixture(
                project,
                draft=(
                    "# Review\n"
                    "本报告为定向证据综述，有别于系统综述，亦无法等同于数据库穷尽检索。[1]\n"
                    "Unlike a systematic review (see e.g. Page et al. PRISMA 2020 statement), "
                    "this study uses targeted seeds [1].\n"
                ),
                metadata_overrides={"search_mode": "targeted"},
            )
            code, report = run_lint(project)
        self.assertEqual(code, 0, json.dumps(report, indent=2))
        self.assertEqual(report["summary"]["errors"], 0)

    def test_empty_ref_no_reports_direct_error(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "empty-ref-no"
            create_fixture(project)
            ev = empty_row("evidence_table.csv")
            ev.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "ref_no": "",
                    "title": "Fixture study",
                    "authors": "Fixture author",
                    "year": "2026",
                    "venue": "Fixture venue",
                    "evidence_strength": "strong",
                    "evidence_checked": "Checked.",
                    "evidence_locator": "p. 3",
                }
            )
            write_csv(project, "evidence_table.csv", [ev])
            code, report = run_lint(project)
        self.assertEqual(code, 1)
        self.assertTrue(
            any(
                i["file"] == "evidence_table.csv" and "missing ref_no" in i["message"]
                for i in report["issues"]
            )
        )


class InitProjectTests(unittest.TestCase):
    def _run_init(self, *extra_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PACKAGE_ROOT / "scripts" / "init_review_project.py"), *extra_args],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_init_auto_detects_zh_and_en_templates_and_writes_utf8_bom(self) -> None:
        with temporary_directory() as directory:
            zh_proj = Path(directory) / "zh-proj"
            res_zh = self._run_init(
                "--output",
                str(zh_proj),
                "--topic",
                "航天器视觉相对位姿估计",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--cutoff-date",
                "2026-10-09",
            )
            self.assertEqual(res_zh.returncode, 0, res_zh.stderr)
            zh_draft = (zh_proj / "review_draft.md").read_text(encoding="utf-8")
            self.assertIn("# 航天器视觉相对位姿估计：定向证据综述", zh_draft)
            self.assertIn("## 摘要", zh_draft)
            self.assertIn("## 参考文献", zh_draft)
            # Verify UTF-8 BOM on generated CSV
            raw_bytes = (zh_proj / "screening.csv").read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            zh_meta = json.loads((zh_proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertFalse(zh_meta["final_year_complete"])
            self.assertEqual(zh_meta["review_type"], "targeted evidence review")

            en_proj = Path(directory) / "en-proj"
            res_en = self._run_init(
                "--output",
                str(en_proj),
                "--topic",
                "Spacecraft Relative Pose Estimation",
                "--start-year",
                "2024",
                "--end-year",
                "2025",
                "--cutoff-date",
                "2025-12-31",
            )
            self.assertEqual(res_en.returncode, 0, res_en.stderr)
            en_draft = (en_proj / "review_draft.md").read_text(encoding="utf-8")
            self.assertIn("# Spacecraft Relative Pose Estimation: Targeted Evidence Review", en_draft)
            self.assertIn("## Abstract", en_draft)
            self.assertIn("## References", en_draft)
            en_meta = json.loads((en_proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertTrue(en_meta["final_year_complete"])

    def test_init_explicit_lang_override(self) -> None:
        with temporary_directory() as directory:
            proj_zh = Path(directory) / "override-zh"
            res_zh = self._run_init(
                "--output",
                str(proj_zh),
                "--topic",
                "Vision Transformer Pose",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--lang",
                "zh",
            )
            self.assertEqual(res_zh.returncode, 0, res_zh.stderr)
            self.assertIn("## 摘要", (proj_zh / "review_draft.md").read_text(encoding="utf-8"))

            proj_en = Path(directory) / "override-en"
            res_en = self._run_init(
                "--output",
                str(proj_en),
                "--topic",
                "多模态位姿估计",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--lang",
                "en",
            )
            self.assertEqual(res_en.returncode, 0, res_en.stderr)
            self.assertIn("## Abstract", (proj_en / "review_draft.md").read_text(encoding="utf-8"))

    def test_init_systematic_mode_allows_prisma_terminology(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "sys-proj"
            res = self._run_init(
                "--output",
                str(proj),
                "--topic",
                "Clinical Sensor Fusion",
                "--start-year",
                "2020",
                "--end-year",
                "2025",
                "--cutoff-date",
                "2026-01-15",
                "--search-mode",
                "systematic",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["search_mode"], "systematic")
            self.assertEqual(meta["review_type"], "protocol-backed systematic review")
            self.assertTrue(meta["final_year_complete"])

            # Populate systematic protocol + PRISMA prose -> must pass without targeted-mode error
            meta["inclusion_criteria"] = ["Peer-reviewed clinical sensor fusion studies"]
            meta["exclusion_criteria"] = ["Editorials and non-empirical papers"]
            (proj / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            write_csv(
                proj,
                "search_log.csv",
                [
                    {
                        **empty_row("search_log.csv"),
                        "search_id": "Q01",
                        "search_mode": "systematic",
                        "source": "PubMed",
                        "query_or_seed": "(clinical sensor fusion) AND 2020:2025[dp]",
                        "search_date": "2026-01-15",
                        "start_year": "2020",
                        "end_year": "2025",
                        "hit_count": "142",
                        "stopping_rule_note": "Full protocol export",
                    }
                ],
            )
            (proj / "review_draft.md").write_text(
                "# Clinical Sensor Fusion: Protocol-Backed Systematic Review\n\n"
                "This PRISMA systematic review follows a registered protocol.\n",
                encoding="utf-8",
            )
            code, report = run_lint(proj)
            self.assertEqual(code, 0, json.dumps(report, indent=2))
            self.assertEqual(report["summary"]["errors"], 0)

    def test_init_rejects_inverted_year_range(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "bad-years"
            res = self._run_init(
                "--output",
                str(proj),
                "--topic",
                "Topic",
                "--start-year",
                "2026",
                "--end-year",
                "2024",
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("--start-year must be <= --end-year", res.stderr)

    def test_init_rejects_invalid_cutoff_date(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "bad-cutoff"
            res = self._run_init(
                "--output",
                str(proj),
                "--topic",
                "Topic",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--cutoff-date",
                "2026-13-40",
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Invalid --cutoff-date", res.stderr)

    def test_init_refuses_non_empty_output_directory(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "non-empty"
            proj.mkdir(parents=True)
            (proj / "existing.txt").write_text("keep me", encoding="utf-8")
            res = self._run_init(
                "--output",
                str(proj),
                "--topic",
                "Topic",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Refusing to overwrite", res.stderr)


class SyncAndEdgeCaseTests(unittest.TestCase):
    def test_sync_derived_three_run_idempotency_and_appendix_preservation(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "idempotent-proj"
            create_fixture(
                project,
                draft=(
                    "# 综述标题\n\n"
                    "正文讨论了研究 [1]。\n\n"
                    "## 参考文献\n\n"
                    "旧占位说明。\n\n"
                    "## 附录\n\n"
                    "附录内容必须完整保留。\n"
                ),
            )
            snapshots: list[str] = []
            for _ in range(3):
                res = subprocess.run(
                    [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(project)],
                    cwd=PACKAGE_ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                snapshots.append((project / "review_draft.md").read_text(encoding="utf-8"))

            self.assertEqual(snapshots[0], snapshots[1])
            self.assertEqual(snapshots[1], snapshots[2])
            self.assertIn("[1] Fixture author (2026). Fixture study.", snapshots[2])
            self.assertIn("## 附录\n\n附录内容必须完整保留。", snapshots[2])

    def test_bibliometrics_conference_jif_error_and_status_warnings(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "bib-checks"
            create_fixture(project)
            bib = empty_row("bibliometrics.csv")
            bib.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "ref_no": "[1]",
                    "venue": "CVPR",
                    "venue_type": "conference",
                    "journal_impact_factor": "9.5",
                    "conference_tier": "CORE A*",
                    "citation_count": "12",
                    "citation_as_of": "",
                    "bibliometric_status": "not_applicable",
                }
            )
            write_csv(project, "bibliometrics.csv", [bib])
            code, report = run_lint(project)

        self.assertEqual(code, 1)
        messages = [i["message"] for i in report["issues"] if i["file"] == "bibliometrics.csv"]
        self.assertTrue(any("must not populate journal_impact_factor" in m for m in messages))
        self.assertTrue(any("bibliometric_status='not_applicable' despite populated" in m for m in messages))
        self.assertTrue(any("citation_count without citation_as_of" in m for m in messages))

    def test_search_log_unknown_record_error_missing_warning_and_zero_pad_resolution(self) -> None:
        with temporary_directory() as directory:
            bad_proj = Path(directory) / "search-bad"
            create_fixture(bad_proj)
            write_csv(
                bad_proj,
                "search_log.csv",
                [
                    {
                        **empty_row("search_log.csv"),
                        "search_id": "Q01",
                        "search_mode": "targeted",
                        "source": "DB",
                        "query_or_seed": "q",
                        "records_exported_or_added": "R99",
                    }
                ],
            )
            code_bad, report_bad = run_lint(bad_proj)

            pad_proj = Path(directory) / "search-pad"
            create_fixture(pad_proj)
            write_csv(
                pad_proj,
                "search_log.csv",
                [
                    {
                        **empty_row("search_log.csv"),
                        "search_id": "Q01",
                        "search_mode": "targeted",
                        "source": "DB",
                        "query_or_seed": "q",
                        "records_exported_or_added": "R1",
                    }
                ],
            )
            code_pad, report_pad = run_lint(pad_proj)

        self.assertEqual(code_bad, 1)
        self.assertTrue(any("unknown record_ids: ['R99']" in i["message"] for i in report_bad["issues"]))
        self.assertTrue(any("missing from search_log.csv" in i["message"] for i in report_bad["issues"]))
        self.assertEqual(code_pad, 0)
        self.assertEqual(report_pad["summary"], {"errors": 0, "warnings": 0})

    def test_duplicate_primary_keys_malformed_doi_and_corrupt_metadata_json(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "corrupt-proj"
            create_fixture(project)
            sc = empty_row("screening.csv")
            sc.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Study",
                    "authors": "Real Author",
                    "year": "2026",
                    "venue": "Venue",
                    "doi": "not-a-valid-doi",
                    "candidate_source": "seed",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "final_decision": "keep",
                }
            )
            # Write duplicate R01 rows with malformed DOI
            write_csv(project, "screening.csv", [sc, sc])
            (project / "metadata.json").write_text("{broken json", encoding="utf-8")
            code, report = run_lint(project)

        self.assertEqual(code, 1)
        self.assertTrue(any("duplicate record_id" in i["message"] for i in report["issues"]))
        self.assertTrue(any("malformed DOI" in i["message"] for i in report["issues"]))
        self.assertTrue(any(i["file"] == "metadata.json" and "invalid JSON" in i["message"] for i in report["issues"]))


class HardenedLintAdversarialTests(unittest.TestCase):
    """Regression suite sealing all 12 red-team bypass vectors (V01-V12)."""

    def _build_multi_study_project(self, project: Path, n_keep: int = 6) -> None:
        init_res = subprocess.run(
            [
                sys.executable,
                str(PACKAGE_ROOT / "scripts" / "init_review_project.py"),
                "--output",
                str(project),
                "--topic",
                "Multi-Study Calibration Topic",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--cutoff-date",
                "2026-12-01",
                "--lang",
                "en",
            ],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(init_res.returncode, 0, init_res.stderr)

        write_csv(
            project,
            "search_log.csv",
            [
                {
                    **empty_row("search_log.csv"),
                    "search_id": "Q01",
                    "search_mode": "targeted",
                    "source": "OpenAlex",
                    "query_or_seed": "calibration query",
                    "search_date": "2026-12-01",
                    "start_year": "2024",
                    "end_year": "2026",
                    "hit_count": "30",
                    "records_exported_or_added": f"R01-R{n_keep:02d}",
                    "stopping_rule_note": "Route saturation",
                }
            ],
        )
        quals = ["high", "moderate", "low", "moderate", "high", "unclear"]
        sc_rows, ev_rows, bm_rows = [], [], []
        for i in range(1, n_keep + 1):
            rid = f"R{i:02d}"
            is_strong = i <= (n_keep - 2)
            strength = "strong" if is_strong else "partial"
            ft_status = "full_text" if is_strong else "abstract_only"
            route = "Route-A" if i % 2 == 1 else "Route-B"
            sc_rows.append(
                {
                    **empty_row("screening.csv"),
                    "record_id": rid,
                    "study_id": f"ST{i:02d}",
                    "title": f"Empirical Study {i} on Robust Systems",
                    "authors": f"Alice Author{i}; Bob Coauthor{i}",
                    "year": str(2024 + (i % 3)),
                    "venue": f"Journal of Systems {((i - 1) % 3) + 1}",
                    "document_type": "journal paper",
                    "doi": f"10.1000/sys.2025.{100 + i}",
                    "source_url": f"https://doi.org/10.1000/sys.2025.{100 + i}",
                    "candidate_source": "Q01 OpenAlex",
                    "retrieval_date": "2026-12-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_a_reason": f"Relevant {i}",
                    "pass_b_decision": "keep",
                    "screening_reason": f"Empirical {i}",
                    "full_text_status": ft_status,
                    "final_decision": "keep",
                }
            )
            ev_rows.append(
                {
                    **empty_row("evidence_table.csv"),
                    "record_id": rid,
                    "study_id": f"ST{i:02d}",
                    "ref_no": f"[{i}]",
                    "cite_key": f"author{i}2025",
                    "title": f"Empirical Study {i} on Robust Systems",
                    "authors": f"Alice Author{i}; Bob Coauthor{i}",
                    "year": str(2024 + (i % 3)),
                    "venue": f"Journal of Systems {((i - 1) % 3) + 1}",
                    "doi": f"10.1000/sys.2025.{100 + i}",
                    "technical_route": route,
                    "datasets": f"Bench-{i} ({1000 * i} samples)",
                    "method": f"Architecture variant {i} trained under schedule {i}.",
                    "comparators": f"Baseline-{i}A and Baseline-{i}B",
                    "outcomes": f"Accuracy (%) and Latency-{i} (ms)",
                    "key_findings": f"Improves accuracy by {i * 1.5:.1f}% at {10 + i} ms.",
                    "limitations": f"Bound to hardware profile {i}.",
                    "evidence_strength": strength,
                    "evidence_direction": "supportive",
                    "evidence_checked": (
                        f"Full text checked including Table {i}."
                        if is_strong
                        else f"verified: Official abstract {i}. not_verified: Paywalled ablations."
                    ),
                    "evidence_locator": f"Sec. 4.{i}, Table {i}, p. {5 + i}" if is_strong else "Publisher abstract",
                    "methodological_quality": quals[(i - 1) % len(quals)],
                    "comparison_validity": "partially_comparable",
                    "citable_claim": f"Variant {i} yields {i * 1.5:.1f}% accuracy gain on Bench-{i}.",
                    "source_url": f"https://doi.org/10.1000/sys.2025.{100 + i}",
                }
            )
            bm_rows.append(
                {
                    **empty_row("bibliometrics.csv"),
                    "record_id": rid,
                    "study_id": f"ST{i:02d}",
                    "ref_no": f"[{i}]",
                    "venue": f"Journal of Systems {((i - 1) % 3) + 1}",
                    "venue_type": "journal",
                    "bibliometric_status": "not_verified",
                }
            )
        write_csv(project, "screening.csv", sc_rows)
        write_csv(project, "evidence_table.csv", ev_rows)
        write_csv(project, "bibliometrics.csv", bm_rows)
        odd = ", ".join(f"[{i}]" for i in range(1, n_keep + 1) if i % 2 == 1)
        even = ", ".join(f"[{i}]" for i in range(1, n_keep + 1) if i % 2 == 0)
        write_csv(
            project,
            "evidence_matrix_by_route.csv",
            [
                {**empty_row("evidence_matrix_by_route.csv"), "route_id": "RT01", "technical_route": "Route-A", "included_refs": odd, "confidence": "moderate"},
                {**empty_row("evidence_matrix_by_route.csv"), "route_id": "RT02", "technical_route": "Route-B", "included_refs": even, "confidence": "moderate"},
            ],
        )
        write_csv(
            project,
            "claim_registry.csv",
            [
                {
                    **empty_row("claim_registry.csv"),
                    "claim_id": "C01",
                    "claim_type": "route",
                    "claim": "Route-A achieves consistent gains.",
                    "supporting_refs": "[1], [3]",
                    "confidence": "moderate",
                    "partial_dependency": "none",
                    "sensitivity_without_partial": "No partial refs in [1], [3].",
                    "evidence_locators": "[1] Table 1, p. 6; [3] Table 3, p. 8",
                    "draft_section": "4",
                }
            ],
        )
        write_csv(
            project,
            "comparison_matrix.csv",
            [
                {
                    **empty_row("comparison_matrix.csv"),
                    "comparison_id": "CMP01",
                    "ref_a": "[1]",
                    "ref_b": "[2]",
                    "comparison_validity": "not_comparable",
                    "reason": "Different datasets",
                }
            ],
        )
        prose = "\n".join(f"Study [{i}] analyzes Bench-{i}." for i in range(1, n_keep + 1))
        (project / "review_draft.md").write_text(
            "# Multi-Study Calibration Topic: Targeted Evidence Review\n\n"
            "## 2. Methods\n\nTargeted evidence review, not a PRISMA systematic review.\n\n"
            f"## 4. Technical Route Synthesis\n\n{prose}\n\n"
            "## References\n",
            encoding="utf-8",
        )
        sync_res = subprocess.run(
            [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(project)],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(sync_res.returncode, 0, sync_res.stderr)

    def _read_rows(self, path: Path) -> list[dict[str, str]]:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_v01_v02_full_text_contradiction_and_chinese_or_vague_strong_locator(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v01-v02"
            self._build_multi_study_project(proj)
            sc = self._read_rows(proj / "screening.csv")
            sc[0]["full_text_status"] = "abstract_only"
            write_csv(proj, "screening.csv", sc)
            ev = self._read_rows(proj / "evidence_table.csv")
            ev[1]["evidence_locator"] = "论文摘要与官方亮点页"
            ev[2]["evidence_locator"] = "Paper summary and general overview"
            write_csv(proj, "evidence_table.csv", ev)
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("full_text_status='abstract_only'" in m for m in msgs))
        self.assertTrue(any("论文摘要与官方亮点页" in m for m in msgs))
        self.assertTrue(any("lacks a concrete full-text section" in m for m in msgs))

    def test_v03_empty_claim_and_comparison_conflict_tables_flagged(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v03"
            self._build_multi_study_project(proj)
            write_csv(proj, "claim_registry.csv", [])
            write_csv(proj, "claim_confidence.csv", [])
            write_csv(proj, "comparison_matrix.csv", [])
            write_csv(proj, "conflict_matrix.csv", [])
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("claim_registry.csv is empty" in m for m in msgs))
        self.assertTrue(any("both comparison_matrix.csv and conflict_matrix.csv are empty" in m for m in msgs))

    def test_v04_v12_pairwise_clone_majority_boilerplate_near_collinearity_and_stubs(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v04-v12"
            self._build_multi_study_project(proj)
            ev = self._read_rows(proj / "evidence_table.csv")
            for idx, row in enumerate(ev):
                sent = f"Variant {idx + 1} achieves steady gain on custom benchmark split {idx + 1}."
                row["method"] = "Method: " + sent
                row["key_findings"] = sent
                row["citable_claim"] = sent
                row["datasets"] = "Standard public dataset" if idx < 5 else "Standard public dataset."
                row["limitations"] = "N/A" if idx == 0 else f"Limit {idx}"
                if row["evidence_strength"] == "strong":
                    row["methodological_quality"] = "high" if idx > 0 else "moderate"
                else:
                    row["methodological_quality"] = "moderate"
            write_csv(proj, "evidence_table.csv", ev)
            subprocess.run([sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)], check=True, capture_output=True)
            _, report = run_lint(proj)

        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("near-duplicate text across paired analytical" in m for m in msgs))
        self.assertTrue(any("column 'datasets' repeats" in m for m in msgs))
        self.assertTrue(any("nearly collinear" in m for m in msgs))
        self.assertTrue(any("stub/placeholder tokens" in m for m in msgs))

    def test_v05_split_catchall_ranges_flag_masked_papers(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v05"
            self._build_multi_study_project(proj, n_keep=12)
            (proj / "review_draft.md").write_text(
                "# Topic\n\n## 2. Methods\n\nTargeted review, not systematic.\n\n"
                "## 4. Synthesis\n\nCluster A [1]–[6] and Cluster B [7]–[12]. Endpoints [1] and [12].\n\n"
                "## References\n",
                encoding="utf-8",
            )
            subprocess.run([sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)], check=True, capture_output=True)
            _, report = run_lint(proj)

        self.assertTrue(
            any("broad multi-ref ranges (>3 refs)" in i["message"] for i in report["issues"])
        )

    def test_v06_systematic_escape_hatch_blocked(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v06"
            self._build_multi_study_project(proj)
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            meta["search_mode"] = "systematic"
            meta["inclusion_criteria"] = []
            meta["exclusion_criteria"] = []
            (proj / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            sl = self._read_rows(proj / "search_log.csv")
            sl[0]["hit_count"] = ""
            write_csv(proj, "search_log.csv", sl)
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("non-systematic search_mode" in m for m in msgs))
        self.assertTrue(any("non-empty inclusion_criteria" in m for m in msgs))
        self.assertTrue(any("query_or_seed and hit_count" in m for m in msgs))

    def test_v07_claim_partial_contradiction_and_ghost_section(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v07"
            self._build_multi_study_project(proj)
            cl = self._read_rows(proj / "claim_registry.csv")
            cl[0]["supporting_refs"] = "[5], [6]"
            cl[0]["partial_dependency"] = "none"
            cl[0]["confidence"] = "high"
            cl[0]["draft_section"] = "99.9 Ghost Section"
            write_csv(proj, "claim_registry.csv", cl)
            subprocess.run([sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)], check=True, capture_output=True)
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("exclusively by partial studies" in m and "partial_dependency='none'" in m for m in msgs))
        self.assertTrue(any("exclusively by partial studies" in m and "confidence='high'" in m for m in msgs))
        self.assertTrue(any("not found in review_draft.md headings" in m for m in msgs))

    def test_v08_v09_v10_v11_duplicates_drift_window_cn_placeholders_and_fake_verified_bib(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v08-v11"
            self._build_multi_study_project(proj)
            sc = self._read_rows(proj / "screening.csv")
            ev = self._read_rows(proj / "evidence_table.csv")
            bm = self._read_rows(proj / "bibliometrics.csv")
            # V08: duplicate study_id, DOI, and version_relation='duplicate' kept
            sc[4]["version_relation"] = "duplicate"
            sc[4]["study_id"] = sc[0]["study_id"]
            sc[4]["doi"] = sc[0]["doi"]
            ev[4]["study_id"] = ev[0]["study_id"]
            ev[4]["doi"] = ev[0]["doi"]
            # V09: out-of-window year + cross-table title/doi drift
            sc[0]["year"] = "2018"
            ev[0]["year"] = "2018"
            ev[1]["title"] = "Completely Unrelated Hallucinated Study"
            # V10: Chinese placeholder in screening + English placeholder in evidence_table
            sc[2]["authors"] = "官网作者列表（待核实）"
            ev[3]["authors"] = "Authors listed on IEEE official record"
            # V11: verified with blank metrics + non-numeric JIF
            bm[0]["bibliometric_status"] = "verified"
            bm[1]["bibliometric_status"] = "verified"
            bm[1]["journal_impact_factor"] = "bad_jif"
            write_csv(proj, "screening.csv", sc)
            write_csv(proj, "evidence_table.csv", ev)
            write_csv(proj, "bibliometrics.csv", bm)
            subprocess.run([sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)], check=True, capture_output=True)
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("version_relation='duplicate'" in m for m in msgs))
        self.assertTrue(any("duplicate study_id among kept records" in m for m in msgs))
        self.assertTrue(any("duplicate DOI among kept records" in m for m in msgs))
        self.assertTrue(any("falls outside metadata window" in m for m in msgs))
        self.assertTrue(any("title differs from screening.csv" in m for m in msgs))
        self.assertTrue(any("官网作者列表" in m for m in msgs))
        self.assertTrue(any("Authors listed on IEEE official record" in m for m in msgs))
        self.assertTrue(any("all metric fields are blank" in m for m in msgs))
        self.assertTrue(any("invalid journal_impact_factor" in m for m in msgs))


class BibTeXAndVerifyCitationsTests(unittest.TestCase):
    def test_sync_derived_exports_bibtex_and_csl_json_and_imports_deduped_bib_seeds(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "bib-roundtrip"
            subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "init_review_project.py"),
                    "--output",
                    str(proj),
                    "--topic",
                    "BibTeX Roundtrip Topic",
                    "--start-year",
                    "2024",
                    "--end-year",
                    "2026",
                ],
                cwd=PACKAGE_ROOT,
                check=True,
                capture_output=True,
            )
            seed_bib = Path(directory) / "seeds.bib"
            seed_bib.write_text(
                "@article{smith2025graph,\n"
                "  author = {Alice Smith and Bob Jones},\n"
                "  title = {{Graph Learning for Robotics}},\n"
                "  journal = {IEEE Robotics Letters},\n"
                "  year = {2025},\n"
                "  doi = {10.1109/LRA.2025.0001}\n"
                "}\n\n"
                "@inproceedings{lee2026pose,\n"
                "  author = {Min Lee},\n"
                "  title = {Fast Pose Estimation},\n"
                "  booktitle = {CVPR},\n"
                "  year = {2026},\n"
                "  url = {https://openaccess.thecvf.com/lee2026}\n"
                "}\n",
                encoding="utf-8",
            )
            # First import should add 2 unique candidates
            res1 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj), "--import-bib", str(seed_bib)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            out1 = json.loads(res1.stdout)
            self.assertEqual(out1["synced"]["imported_bib_records"], 2)

            # Second import of same .bib should deduplicate and add 0
            res2 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj), "--import-bib", str(seed_bib)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            out2 = json.loads(res2.stdout)
            self.assertEqual(out2["synced"]["imported_bib_records"], 0)

            # Mark R01 kept and populate evidence_table -> sync_derived should export references.bib & references.csl.json
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_rows = list(csv.DictReader(handle))
            sc_rows[0]["pass_a_decision"] = "keep"
            sc_rows[0]["pass_b_decision"] = "keep"
            sc_rows[0]["final_decision"] = "keep"
            sc_rows[0]["full_text_status"] = "full_text"
            sc_rows[1]["pass_a_decision"] = "exclude"
            sc_rows[1]["pass_b_decision"] = "not_applicable"
            sc_rows[1]["final_decision"] = "exclude"
            sc_rows[1]["pass_a_reason"] = "Excluded for test"
            write_csv(proj, "screening.csv", sc_rows)

            ev = {
                **empty_row("evidence_table.csv"),
                "record_id": sc_rows[0]["record_id"],
                "study_id": sc_rows[0]["study_id"],
                "ref_no": "[1]",
                "cite_key": "smith2025graph",
                "title": sc_rows[0]["title"],
                "authors": sc_rows[0]["authors"],
                "year": sc_rows[0]["year"],
                "venue": sc_rows[0]["venue"],
                "doi": sc_rows[0]["doi"],
                "evidence_strength": "strong",
                "evidence_locator": "Sec. 4, Table 1, p. 5",
                "methodological_quality": "high",
                "source_url": sc_rows[0]["source_url"],
            }
            write_csv(proj, "evidence_table.csv", [ev])
            res3 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue(json.loads(res3.stdout)["synced"]["bib_and_csl_exported"])
            bib_text = (proj / "references.bib").read_text(encoding="utf-8")
            csl_data = json.loads((proj / "references.csl.json").read_text(encoding="utf-8"))
            self.assertIn("@article{smith2025graph,", bib_text)
            self.assertIn("Alice Smith and Bob Jones", bib_text)
            self.assertIn("doi = {10.1109/LRA.2025.0001}", bib_text)
            self.assertEqual(len(csl_data), 1)
            self.assertEqual(csl_data[0]["id"], "smith2025graph")
            self.assertEqual(csl_data[0]["DOI"], "10.1109/LRA.2025.0001")

    def test_verify_citations_offline_mocked_cascade(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "verify-mock"
            create_fixture(proj)
            sc_rows = [
                {
                    **empty_row("screening.csv"),
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Real Verified Paper on Spacecraft Pose",
                    "authors": "Eva A. M. van Dis; Bob Jones",
                    "year": "2025",
                    "venue": "Science",
                    "doi": "10.1000/real.2025.1",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R02",
                    "study_id": "S02",
                    "title": "Chimeric Hallucinated Paper Title",
                    "authors": "Mallory Fake",
                    "year": "2025",
                    "venue": "Nature",
                    "doi": "10.1000/chimera.2025.2",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R03",
                    "study_id": "S03",
                    "title": "Retracted Study on Materials Discovery",
                    "authors": "Jane Doe",
                    "year": "2024",
                    "venue": "arXiv",
                    "doi": "10.48550/arXiv.2412.17866",
                    "source_url": "https://arxiv.org/abs/2412.17866",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R04",
                    "study_id": "S04",
                    "title": "Conference Paper Without Crossref DOI",
                    "authors": "Lin Chen",
                    "year": "2025",
                    "venue": "ICLR",
                    "doi": "",
                    "source_url": "https://openreview.net/forum?id=abc",
                    "final_decision": "keep",
                },
            ]
            write_csv(proj, "screening.csv", sc_rows)

            def fake_http_get(url: str, **kwargs):
                if "api.openalex.org/works?filter=doi" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "id": "https://openalex.org/W1",
                                    "display_name": "Real Verified Paper on Spacecraft Pose",
                                    "publication_year": 2025,
                                    "doi": "https://doi.org/10.1000/real.2025.1",
                                    "is_retracted": False,
                                    "cited_by_count": 42,
                                    "open_access": {"oa_url": "https://example.org/r01.pdf"},
                                    "authorships": [{"author": {"display_name": "Alice Smith"}}],
                                }
                            ]
                        }
                    ), None
                if "api.crossref.org/works/10.1000%2Freal.2025.1" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "DOI": "10.1000/real.2025.1",
                                "title": ["Real Verified Paper on Spacecraft Pose"],
                                "issued": {"date-parts": [[2025]]},
                                "author": [{"family": "van Dis"}],
                            }
                        }
                    ), None
                if "api.crossref.org/works/10.1000%2Fchimera.2025.2" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "DOI": "10.1000/chimera.2025.2",
                                "title": ["Totally Different Real Article on Marine Biology"],
                                "issued": {"date-parts": [[2025]]},
                                "author": [{"family": "Other"}],
                            }
                        }
                    ), None
                if "export.arxiv.org/api/query" in url:
                    xml_body = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">'
                        "<entry>"
                        "<title>Retracted Study on Materials Discovery</title>"
                        "<published>2024-12-20T00:00:00Z</published>"
                        "<summary>This paper has been withdrawn by the author.</summary>"
                        "<author><name>Jane Doe</name></author>"
                        "</entry></feed>"
                    )
                    return 200, xml_body, None
                if "api.openalex.org/works?search=" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "id": "https://openalex.org/W4",
                                    "display_name": "Conference Paper Without Crossref DOI",
                                    "publication_year": 2025,
                                    "doi": "",
                                    "is_retracted": False,
                                    "cited_by_count": 11,
                                    "authorships": [{"author": {"display_name": "Lin Chen"}}],
                                }
                            ]
                        }
                    ), None
                return 404, None, None

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http_get):
                report = verify_citations.verify_project(proj, mailto="test@example.org")

        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["summary"]["verified"], 2)
        self.assertEqual(report["summary"]["title_mismatch_chimera"], 1)
        self.assertEqual(report["summary"]["retracted"], 1)
        by_id = {r["record_id"]: r for r in report["records"]}
        self.assertEqual(by_id["R01"]["status"], "verified")
        self.assertTrue(by_id["R01"]["first_author_matched"])
        self.assertEqual(by_id["R01"]["cited_by_count"], 42)
        self.assertEqual(by_id["R02"]["status"], "title_mismatch_chimera")
        self.assertEqual(by_id["R03"]["status"], "retracted")
        self.assertEqual(by_id["R04"]["status"], "verified")


if __name__ == "__main__":
    unittest.main()
