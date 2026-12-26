from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest import mock

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "skills" / "evidence-lit-review"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from scripts import (
    atomic_io,
    fetch_open_fulltext,
    lit_search,
    plan_extract_batches,
    review_lint,
    review_status,
    sync_derived,
    upsert_records,
    verify_citations,
    verify_numeric_grounding,
)
from scripts.review_lint import refs_in, scan_citations
from scripts.schema import CSV_SCHEMAS, OPTIONAL_FILES, SCHEMA_VERSION, default_ai_disclosure


def write_csv(project: Path, filename: str, rows: list[dict[str, object]]) -> None:
    path = project / filename
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_SCHEMAS[filename])
        writer.writeheader()
        writer.writerows(rows)


def write_raw_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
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
            "version_relation": "independent",
            "pass_a_decision": "keep",
            "pass_b_decision": "keep",
            "full_text_status": "full_text" if evidence_strength == "strong" else "abstract_only",
            "final_decision": "keep",
        }
    )
    write_csv(project, "screening.csv", [screening])

    if include_evidence:
        evidence = empty_row("evidence_table.csv")
        evidence.update(
            {
                "record_id": "R01",
                "ref_no": "[1]",
                "cite_key": "Fixture2026",
                "technical_route": "fixture route",
                "evidence_strength": evidence_strength,
                "evidence_checked": evidence_checked,
                "evidence_locator": "Sec. 3, Table 1, p. 4" if evidence_strength == "strong" else "Publisher abstract",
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
                    "search_method": "keyword_search",
                    "source": "fixture",
                    "query_or_seed": "fixture query",
                    "search_date": "2026-01-01",
                    "start_year": "2026",
                    "end_year": "2026",
                    "records_exported_or_added": "R01",
                    "stopping_rule_note": "fixture stop",
                }
            )
            write_csv(project, filename, [search])
        else:
            write_csv(project, filename, [])

    metadata: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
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
        "ai_assistance_disclosure": default_ai_disclosure(
            model_or_agent="fixture-agent",
            initial_tool="init_review_project.py",
        ),
    }
    metadata.update(metadata_overrides or {})
    (project / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (project / "review_draft.md").write_text(draft, encoding="utf-8")


def run_lint(project: Path, *, strict: bool = False) -> tuple[int, dict]:
    report_path = project / "test_lint_report.json"
    cmd = [
        sys.executable,
        str(PACKAGE_ROOT / "scripts" / "review_lint.py"),
        str(project),
        "--output",
        str(report_path),
    ]
    if strict:
        cmd.append("--strict")
    result = subprocess.run(
        cmd,
        cwd=PACKAGE_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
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
                    "ref_no": "[1]",
                    "cite_key": "Fixture2026",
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

    def test_placeholder_authors_and_targeted_systematic_claim_fail_while_prisma_traice_passes(self) -> None:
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
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                }
            )
            write_csv(project, "screening.csv", [sc])
            code, report = run_lint(project)

            negated = Path(directory) / "negated-disclaimer-with-prisma-traice"
            create_fixture(
                negated,
                draft=(
                    "# Review\n"
                    "This is a targeted evidence review, not a systematic review or PRISMA study [1].\n"
                    "AI assistance disclosure follows Cochrane-RAISE / PRISMA-trAIce principles.\n"
                ),
                metadata_overrides={"search_mode": "targeted"},
            )
            code_neg, report_neg = run_lint(negated, strict=True)

        self.assertEqual(code, 1)
        self.assertTrue(any("placeholder authors" in i["message"] for i in report["issues"]))
        self.assertTrue(any("mentions systematic review / PRISMA" in i["message"] for i in report["issues"]))
        self.assertEqual(code_neg, 0, json.dumps(report_neg, indent=2))
        self.assertEqual(report_neg["summary"]["errors"], 0)

    def test_anti_boilerplate_and_matrix_validation_plus_obsolete_v2_file_warning(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "matrix-and-boilerplate"
            create_fixture(project)
            (project / "claim_confidence.csv").write_text("claim_id\nC01\n", encoding="utf-8")

            cmp_row = empty_row("comparison_matrix.csv")
            cmp_row.update({"comparison_id": "CMP01", "ref_a": "[1]", "ref_b": "[77]", "comparison_validity": "not_comparable"})
            write_csv(project, "comparison_matrix.csv", [cmp_row])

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
        self.assertIn("comparison_matrix.csv", files_with_errors)
        self.assertIn("conflict_matrix.csv", files_with_errors)
        self.assertIn("evidence_matrix_by_route.csv", files_with_errors)
        self.assertIn("coverage_audit.csv", files_with_errors)
        self.assertTrue(
            any(i["file"] == "claim_confidence.csv" and "migrate_v2_to_v3.py" in i["message"] for i in report["issues"])
        )
        self.assertTrue(
            any(i["file"] == "claim_registry.csv" and "generic evidence_locators" in i["message"] for i in report["issues"])
        )

    def test_sync_derived_populates_tables_ccf_tiers_and_passes_strict_lint_cleanly(self) -> None:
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
                    "--ai-model",
                    "test-agent-v3",
                ],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(init_res.returncode, 0, init_res.stderr)
            self.assertFalse((project / "claim_confidence.csv").exists())

            # Blank initialized project passes strict lint with 0 errors and 0 warnings
            blank_code, blank_report = run_lint(project, strict=True)
            self.assertEqual(blank_code, 0)
            self.assertEqual(blank_report["summary"], {"errors": 0, "warnings": 0})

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
                "arxiv_id": "2411.01234",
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
                "arxiv_id": "",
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
                "arxiv_id": "2501.09999",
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
                        "search_method": "keyword_search",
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

            # Pure 21-column evidence_table rows (zero duplicate bibliographic columns!)
            e1 = {
                **empty_row("evidence_table.csv"),
                "record_id": "R01",
                "ref_no": "",
                "cite_key": "Chen2025",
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
                "ref_no": "",
                "cite_key": "Rossi2026",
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
            (project / "review_draft.md").write_text(
                "# Synthetic Calibration Topic\n\n"
                "## 2. Methods\n\n"
                "This targeted evidence review (not a systematic review) used AI-assisted extraction "
                "aligned with Cochrane-RAISE / PRISMA-trAIce; human verification status is pending.\n\n"
                "## 4. Technical Route Synthesis\n\n"
                "Synthetic and hardware evidence synthesizes [1] and [2].\n",
                encoding="utf-8",
            )

            # Notice we leave bibliometrics.csv blank -> sync_derived auto-initializes rows and CCF-A for CVPR!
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
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(sync_res.returncode, 0, sync_res.stderr)

            code, report = run_lint(project, strict=True)
            draft_after = (project / "review_draft.md").read_text(encoding="utf-8")
            with (project / "bibliometrics.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                bib_after = list(csv.DictReader(handle))
            meta_after = json.loads((project / "metadata.json").read_text(encoding="utf-8"))

        self.assertEqual(code, 0, json.dumps(report, indent=2))
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0})
        self.assertIn("## References", draft_after)
        self.assertIn("[1] Lin Chen; Priya Nair (2025).", draft_after)
        self.assertIn("[partial evidence]", draft_after)
        self.assertEqual(bib_after[0]["conference_tier"], "CCF-A")
        self.assertEqual(bib_after[0]["bibliometric_status"], "partial")
        self.assertEqual(bib_after[1]["bibliometric_status"], "not_verified")
        self.assertIn("sync_derived.py", meta_after["ai_assistance_disclosure"]["verification_tools_run"])
        self.assertIn("review_lint.py", meta_after["ai_assistance_disclosure"]["verification_tools_run"])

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
                    "ref_no": "",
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

    def test_init_auto_detects_zh_and_en_templates_and_writes_v3_disclosure(self) -> None:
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
                "--ai-model",
                "codex-v3",
            )
            self.assertEqual(res_zh.returncode, 0, res_zh.stderr)
            zh_draft = (zh_proj / "review_draft.md").read_text(encoding="utf-8")
            self.assertIn("# 航天器视觉相对位姿估计：定向证据综述", zh_draft)
            self.assertIn("### 2.1 AI 辅助与人工复核声明", zh_draft)
            self.assertIn("## 参考文献", zh_draft)
            raw_bytes = (zh_proj / "screening.csv").read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            zh_meta = json.loads((zh_proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(zh_meta["schema_version"], "3.0")
            self.assertFalse(zh_meta["final_year_complete"])
            self.assertEqual(zh_meta["review_type"], "targeted evidence review")
            self.assertEqual(zh_meta["ai_assistance_disclosure"]["model_or_agent"], "codex-v3")
            self.assertEqual(zh_meta["ai_assistance_disclosure"]["human_verification_status"], "pending")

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
            self.assertIn("### 2.1 AI Assistance and Human Verification Disclosure", en_draft)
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
                        "search_method": "keyword_search",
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

    def test_init_rejects_inverted_year_range_invalid_cutoff_and_non_empty_dir(self) -> None:
        with temporary_directory() as directory:
            bad_yr = self._run_init("--output", str(Path(directory) / "yr"), "--topic", "T", "--start-year", "2026", "--end-year", "2024")
            self.assertNotEqual(bad_yr.returncode, 0)
            self.assertIn("--start-year must be <= --end-year", bad_yr.stderr)

            bad_dt = self._run_init("--output", str(Path(directory) / "dt"), "--topic", "T", "--start-year", "2024", "--end-year", "2026", "--cutoff-date", "2026-13-40")
            self.assertNotEqual(bad_dt.returncode, 0)
            self.assertIn("Invalid --cutoff-date", bad_dt.stderr)

            non_empty = Path(directory) / "non-empty"
            non_empty.mkdir(parents=True)
            (non_empty / "existing.txt").write_text("keep me", encoding="utf-8")
            bad_dir = self._run_init("--output", str(non_empty), "--topic", "T", "--start-year", "2024", "--end-year", "2026")
            self.assertNotEqual(bad_dir.returncode, 0)
            self.assertIn("Refusing to overwrite", bad_dir.stderr)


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
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                snapshots.append((project / "review_draft.md").read_text(encoding="utf-8"))

            self.assertEqual(snapshots[0], snapshots[1])
            self.assertEqual(snapshots[1], snapshots[2])
            self.assertIn("[1] Author F. Fixture study[J]. Fixture venue, 2026.", snapshots[2])
            self.assertIn("## 附录\n\n附录内容必须完整保留。", snapshots[2])

    def test_bibliometrics_conference_jif_error_and_status_warnings(self) -> None:
        with temporary_directory() as directory:
            project = Path(directory) / "bib-checks"
            create_fixture(project)
            bib = empty_row("bibliometrics.csv")
            bib.update(
                {
                    "record_id": "R01",
                    "ref_no": "[1]",
                    "venue": "CVPR",
                    "venue_type": "conference",
                    "journal_impact_factor": "9.5",
                    "conference_tier": "CCF-A",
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
                        "search_method": "keyword_search",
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
                        "search_method": "keyword_search",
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

    def test_duplicate_primary_keys_malformed_identifiers_and_corrupt_metadata_json(self) -> None:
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
                    "arxiv_id": "https://arxiv.org/abs/2409.13740",
                    "openreview_id": "bad id!",
                    "candidate_source": "seed",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                }
            )
            write_csv(project, "screening.csv", [sc, sc])
            (project / "metadata.json").write_text("{broken json", encoding="utf-8")
            code, report = run_lint(project)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("duplicate record_id" in m for m in msgs))
        self.assertTrue(any("malformed DOI" in m for m in msgs))
        self.assertTrue(any("malformed arxiv_id" in m for m in msgs))
        self.assertTrue(any("malformed openreview_id" in m for m in msgs))
        self.assertTrue(any(i["file"] == "metadata.json" and "invalid JSON" in i["message"] for i in report["issues"]))


class HardenedLintAdversarialTests(unittest.TestCase):
    """Regression suite sealing all 12 red-team bypass vectors (V01-V12) on v3.0."""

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
                "--ai-model",
                "calibration-agent",
            ],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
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
                    "search_method": "keyword_search",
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
                    "ref_no": f"[{i}]",
                    "cite_key": f"author{i}2025",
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
                }
            )
            bm_rows.append(
                {
                    **empty_row("bibliometrics.csv"),
                    "record_id": rid,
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
                    "split_or_design": "different splits",
                    "protocol_or_regime": "supervised",
                    "comparison_validity": "not_comparable",
                    "reason": "Different datasets",
                }
            ],
        )
        prose = "\n".join(f"Study [{i}] analyzes Bench-{i}." for i in range(1, n_keep + 1))
        (project / "review_draft.md").write_text(
            "# Multi-Study Calibration Topic: Targeted Evidence Review\n\n"
            "## 2. Methods\n\nTargeted evidence review, not a PRISMA systematic review. "
            "AI-assisted synthesis aligned with Cochrane-RAISE / PRISMA-trAIce.\n\n"
            f"## 4. Technical Route Synthesis\n\n{prose}\n\n"
            "## References\n",
            encoding="utf-8",
        )
        sync_res = subprocess.run(
            [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(project)],
            cwd=PACKAGE_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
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
                "# Topic\n\n## 2. Methods\n\nTargeted review, not systematic. AI-assisted synthesis (Cochrane-RAISE).\n\n"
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

    def test_v08_v09_v10_v11_duplicates_stale_map_window_placeholders_and_fake_verified_bib(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "v08-v11"
            self._build_multi_study_project(proj)
            sc = self._read_rows(proj / "screening.csv")
            bm = self._read_rows(proj / "bibliometrics.csv")
            # V08: duplicate study_id, DOI, arxiv_id, openreview_id, and version_relation='duplicate' kept
            sc[0]["arxiv_id"] = "2409.13740v1"
            sc[0]["openreview_id"] = "abcDEF123"
            sc[4]["version_relation"] = "duplicate"
            sc[4]["study_id"] = sc[0]["study_id"]
            sc[4]["doi"] = sc[0]["doi"]
            sc[4]["arxiv_id"] = "2409.13740v2"
            sc[4]["openreview_id"] = "abcDEF123"
            # V09: out-of-window year
            sc[0]["year"] = "2018"
            # V10: Chinese & English placeholder authors in screening
            sc[2]["authors"] = "官网作者列表（待核实）"
            sc[3]["authors"] = "Authors listed on IEEE official record"
            # V11: verified with blank metrics + non-numeric JIF
            bm[0]["bibliometric_status"] = "verified"
            bm[1]["bibliometric_status"] = "verified"
            bm[1]["journal_impact_factor"] = "bad_jif"
            write_csv(proj, "screening.csv", sc)
            write_csv(proj, "bibliometrics.csv", bm)
            subprocess.run([sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)], check=True, capture_output=True)
            # Mutate screening title without syncing to trigger screening<->reference_map drift warning
            sc[1]["title"] = "Updated Screening Title Without Sync"
            write_csv(proj, "screening.csv", sc)
            code, report = run_lint(proj)

        self.assertEqual(code, 1)
        msgs = [i["message"] for i in report["issues"]]
        self.assertTrue(any("version_relation='duplicate'" in m for m in msgs))
        self.assertTrue(any("duplicate study_id among kept records" in m for m in msgs))
        self.assertTrue(any("duplicate DOI among kept records" in m for m in msgs))
        self.assertTrue(any("duplicate arxiv_id among kept records" in m for m in msgs))
        self.assertTrue(any("duplicate openreview_id among kept records" in m for m in msgs))
        self.assertTrue(any("falls outside metadata window" in m for m in msgs))
        self.assertTrue(any("title differs from screening.csv" in m for m in msgs))
        self.assertTrue(any("官网作者列表" in m for m in msgs))
        self.assertTrue(any("Authors listed on IEEE official record" in m for m in msgs))
        self.assertTrue(any("all metric fields are blank" in m for m in msgs))
        self.assertTrue(any("invalid journal_impact_factor" in m for m in msgs))


class BibTeXAndVerifyCitationsTests(unittest.TestCase):
    def test_sync_derived_exports_bibtex_with_eprint_and_imports_deduped_bib_seeds(self) -> None:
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
                "  doi = {10.1109/LRA.2025.0001},\n"
                "  eprint = {2409.13740},\n"
                "  archivePrefix = {arXiv}\n"
                "}\n\n"
                "@inproceedings{lee2026pose,\n"
                "  author = {Min Lee},\n"
                "  title = {Fast Pose Estimation},\n"
                "  booktitle = {ICLR},\n"
                "  year = {2026},\n"
                "  url = {https://openreview.net/forum?id=abcDEF123}\n"
                "}\n",
                encoding="utf-8",
            )
            res1 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj), "--import-bib", str(seed_bib)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            self.assertEqual(json.loads(res1.stdout)["synced"]["imported_bib_records"], 2)

            res2 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj), "--import-bib", str(seed_bib)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            self.assertEqual(json.loads(res2.stdout)["synced"]["imported_bib_records"], 0)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_rows = list(csv.DictReader(handle))
            self.assertEqual(sc_rows[0]["arxiv_id"], "2409.13740")
            self.assertEqual(sc_rows[1]["openreview_id"], "abcDEF123")

            with (proj / "search_log.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sl_rows = list(csv.DictReader(handle))
            self.assertEqual(sl_rows[0]["search_method"], "seed_import")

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
                "ref_no": "[1]",
                "cite_key": "smith2025graph",
                "evidence_strength": "strong",
                "evidence_locator": "Sec. 4, Table 1, p. 5",
                "methodological_quality": "high",
            }
            write_csv(proj, "evidence_table.csv", [ev])
            res3 = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "sync_derived.py"), str(proj)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            self.assertTrue(json.loads(res3.stdout)["synced"]["bib_and_csl_exported"])
            bib_text = (proj / "references.bib").read_text(encoding="utf-8")
            csl_data = json.loads((proj / "references.csl.json").read_text(encoding="utf-8"))
            self.assertIn("@article{smith2025graph,", bib_text)
            self.assertIn("eprint = {2409.13740}", bib_text)
            self.assertIn("archivePrefix = {arXiv}", bib_text)
            self.assertEqual(len(csl_data), 1)
            self.assertEqual(csl_data[0]["DOI"], "10.1109/LRA.2025.0001")

    def test_verify_citations_offline_mocked_cascade_with_native_arxiv_and_openreview(self) -> None:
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
                    "arxiv_id": "2412.17866",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R04",
                    "study_id": "S04",
                    "title": "Fresh ICLR Paper Only On OpenReview",
                    "authors": "Lin Chen",
                    "year": "2026",
                    "venue": "ICLR",
                    "openreview_id": "xyz987ABC",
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
                    return 200, json.dumps({"results": []}), None
                if "api2.openreview.net/notes?id=xyz987ABC" in url:
                    return 200, json.dumps(
                        {
                            "notes": [
                                {
                                    "content": {
                                        "title": {"value": "Fresh ICLR Paper Only On OpenReview"},
                                        "authors": {"value": ["Lin Chen"]},
                                        "venue": {"value": "ICLR 2026 Poster"},
                                    }
                                }
                            ]
                        }
                    ), None
                return 404, None, None

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http_get):
                report = verify_citations.verify_project(proj, mailto="test@example.org")
            meta_after = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))

        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["summary"]["verified"], 2)
        self.assertEqual(report["summary"]["title_mismatch_chimera"], 1)
        self.assertEqual(report["summary"]["retracted"], 1)
        by_id = {r["record_id"]: r for r in report["records"]}
        self.assertEqual(by_id["R01"]["status"], "verified")
        self.assertTrue(by_id["R01"]["first_author_matched"])
        self.assertEqual(by_id["R02"]["status"], "title_mismatch_chimera")
        self.assertEqual(by_id["R03"]["status"], "retracted")
        self.assertEqual(by_id["R04"]["status"], "verified")
        self.assertEqual(by_id["R04"]["source"], "OpenReview")
        self.assertIn("verify_citations.py", meta_after["ai_assistance_disclosure"]["verification_tools_run"])


class LitSearchTests(unittest.TestCase):
    def _init_project(self, project: Path) -> None:
        subprocess.run(
            [
                sys.executable,
                str(PACKAGE_ROOT / "scripts" / "init_review_project.py"),
                "--output",
                str(project),
                "--topic",
                "Spacecraft Pose Estimation",
                "--start-year",
                "2024",
                "--end-year",
                "2026",
                "--ai-model",
                "search-test-agent",
            ],
            cwd=PACKAGE_ROOT,
            check=True,
            capture_output=True,
        )

    def test_multi_source_query_deduplication_and_retracted_auto_exclusion(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "search-dedup"
            self._init_project(proj)

            def fake_get(url: str, **kwargs):
                if "api.openalex.org/works?" in url and "search=" in url:
                    return 200, json.dumps(
                        {
                            "meta": {"count": 2},
                            "results": [
                                {
                                    "id": "https://openalex.org/W100",
                                    "display_name": "Keypoint Transformer for Spacecraft 6DoF Pose",
                                    "publication_year": 2025,
                                    "type": "proceedings-article",
                                    "doi": "https://doi.org/10.1109/CVPR.2025.100",
                                    "cited_by_count": 19,
                                    "is_retracted": False,
                                    "authorships": [{"author": {"display_name": "Lin Chen"}}],
                                    "primary_location": {
                                        "landing_page_url": "https://arxiv.org/abs/2501.01234",
                                        "source": {"display_name": "CVPR", "type": "conference"},
                                    },
                                },
                                {
                                    "id": "https://openalex.org/W999",
                                    "display_name": "Retracted Satellite Vision Claim",
                                    "publication_year": 2024,
                                    "type": "article",
                                    "doi": "https://doi.org/10.1000/ret.2024.9",
                                    "cited_by_count": 1,
                                    "is_retracted": True,
                                    "authorships": [{"author": {"display_name": "Bad Actor"}}],
                                    "primary_location": {"source": {"display_name": "Journal X", "type": "journal"}},
                                },
                            ],
                        }
                    ), None
                if "export.arxiv.org/api/query" in url:
                    # Returns duplicate of W100 (via arxiv_id 2501.01234v2) + one unique arXiv preprint
                    xml_body = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom" '
                        'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
                        "<opensearch:totalResults>2</opensearch:totalResults>"
                        "<entry>"
                        "<id>http://arxiv.org/abs/2501.01234v2</id>"
                        "<title>Keypoint Transformer for Spacecraft 6DoF Pose</title>"
                        "<published>2025-01-10T00:00:00Z</published>"
                        "<summary>Abstract.</summary>"
                        "<author><name>Lin Chen</name></author>"
                        "</entry>"
                        "<entry>"
                        "<id>http://arxiv.org/abs/2503.05555v1</id>"
                        "<title>Event-Camera Orbital Pose Tracking Under Solar Glare</title>"
                        "<published>2025-03-12T00:00:00Z</published>"
                        "<summary>Event camera spacecraft pose.</summary>"
                        "<author><name>Sara Ahmed</name></author>"
                        "</entry></feed>"
                    )
                    return 200, xml_body, None
                if "api.semanticscholar.org/graph/v1/paper/search" in url:
                    # Returns title-duplicate of Event-Camera paper + one unique OpenReview paper
                    return 200, json.dumps(
                        {
                            "total": 2,
                            "data": [
                                {
                                    "title": "Event Camera Orbital Pose Tracking Under Solar Glare",
                                    "year": 2025,
                                    "venue": "arXiv",
                                    "authors": [{"name": "Sara Ahmed"}],
                                    "externalIds": {"ArXiv": "2503.05555"},
                                    "citationCount": 4,
                                },
                                {
                                    "title": "Unsupervised Domain Adaptation for Non-Cooperative Rendezvous",
                                    "year": 2026,
                                    "venue": "ICLR",
                                    "publicationTypes": ["Conference"],
                                    "authors": [{"name": "Jun Park"}],
                                    "externalIds": {},
                                    "openAccessPdf": {"url": "https://openreview.net/pdf?id=orPose2026"},
                                    "citationCount": 7,
                                },
                            ],
                        }
                    ), None
                return 404, None, "not_found"

            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_get), redirect_stdout(io.StringIO()):
                rc = lit_search.main(
                    [
                        str(proj),
                        "--query",
                        "spacecraft pose",
                        "--sources",
                        "openalex,arxiv,s2",
                        "--max-results",
                        "10",
                    ]
                )
            self.assertEqual(rc, 0)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_rows = list(csv.DictReader(handle))
            with (proj / "search_log.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sl_rows = list(csv.DictReader(handle))
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))

        # 2 from OpenAlex + 1 unique from arXiv + 1 unique from S2 = 4 unique rows
        self.assertEqual(len(sc_rows), 4)
        self.assertEqual(sc_rows[0]["arxiv_id"], "2501.01234")
        self.assertEqual(sc_rows[1]["final_decision"], "exclude")
        self.assertIn("retracted", sc_rows[1]["screening_reason"].lower())
        self.assertEqual(sc_rows[3]["openreview_id"], "orPose2026")
        self.assertEqual(len(sl_rows), 3)
        self.assertTrue(all(r["search_method"] == "keyword_search" for r in sl_rows))
        self.assertIn("lit_search.py", meta["ai_assistance_disclosure"]["verification_tools_run"])

    def test_snowball_backward_and_forward_and_enrich_bibliometrics(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "snowball-enrich"
            self._init_project(proj)
            seed_sc = {
                **empty_row("screening.csv"),
                "record_id": "R01",
                "study_id": "S01",
                "title": "Seed CVPR Spacecraft Paper",
                "authors": "Lin Chen",
                "year": "2025",
                "venue": "CVPR",
                "document_type": "conference paper",
                "doi": "10.1109/CVPR.2025.100",
                "candidate_source": "Q01 seed",
                "pass_a_decision": "keep",
                "pass_b_decision": "keep",
                "full_text_status": "full_text",
                "final_decision": "keep",
            }
            workshop_sc = {
                **seed_sc,
                "record_id": "R02",
                "study_id": "S02",
                "title": "CVPR Workshop Companion Study",
                "venue": "CVPR Workshop on Space Vision",
                "document_type": "workshop paper",
                "doi": "10.1109/CVPRW.2025.200",
            }
            write_csv(proj, "screening.csv", [seed_sc, workshop_sc])
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {**empty_row("evidence_table.csv"), "record_id": "R01", "ref_no": "[1]", "evidence_strength": "strong", "evidence_locator": "p. 4"},
                    {**empty_row("evidence_table.csv"), "record_id": "R02", "ref_no": "[2]", "evidence_strength": "strong", "evidence_locator": "p. 3"},
                ],
            )

            def fake_get(url: str, **kwargs):
                if "api.openalex.org/works/https://doi.org/10.1109%2FCVPR.2025.100" in url:
                    return 200, json.dumps(
                        {
                            "id": "https://openalex.org/W100",
                            "display_name": "Seed CVPR Spacecraft Paper",
                            "cited_by_count": 33,
                            "referenced_works": ["https://openalex.org/W50"],
                        }
                    ), None
                if "filter=openalex%3AW50" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "id": "https://openalex.org/W50",
                                    "display_name": "Foundational SPEED+ Benchmark Dataset",
                                    "publication_year": 2024,
                                    "type": "article",
                                    "doi": "https://doi.org/10.2514/1.A35123",
                                    "cited_by_count": 120,
                                    "is_retracted": False,
                                    "authorships": [{"author": {"display_name": "Tae Ha Park"}}],
                                    "primary_location": {"source": {"display_name": "Journal of Spacecraft and Rockets", "type": "journal"}},
                                }
                            ]
                        }
                    ), None
                if "filter=cites%3AW100" in url:
                    return 200, json.dumps(
                        {
                            "meta": {"count": 1},
                            "results": [
                                {
                                    "id": "https://openalex.org/W201",
                                    "display_name": "Follow-Up ECCV Orbital Gaussian Splatting",
                                    "publication_year": 2026,
                                    "type": "proceedings-article",
                                    "doi": "https://doi.org/10.1007/eccv.2026.201",
                                    "cited_by_count": 5,
                                    "is_retracted": False,
                                    "authorships": [{"author": {"display_name": "Mei Wang"}}],
                                    "primary_location": {"source": {"display_name": "ECCV", "type": "conference"}},
                                }
                            ],
                        }
                    ), None
                if "filter=doi%3A" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "id": "https://openalex.org/W100",
                                    "display_name": "Seed CVPR Spacecraft Paper",
                                    "publication_year": 2025,
                                    "type": "proceedings-article",
                                    "doi": "https://doi.org/10.1109/CVPR.2025.100",
                                    "cited_by_count": 33,
                                    "primary_location": {"source": {"display_name": "CVPR", "type": "conference"}},
                                },
                                {
                                    "id": "https://openalex.org/W102",
                                    "display_name": "CVPR Workshop Companion Study",
                                    "publication_year": 2025,
                                    "type": "proceedings-article",
                                    "doi": "https://doi.org/10.1109/CVPRW.2025.200",
                                    "cited_by_count": 4,
                                    "primary_location": {"source": {"display_name": "CVPR Workshop", "type": "conference"}},
                                },
                            ]
                        }
                    ), None
                return 404, None, "not_found"

            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_get), redirect_stdout(io.StringIO()):
                rc = lit_search.main(
                    [
                        str(proj),
                        "--snowball-from",
                        "R01",
                        "--direction",
                        "both",
                        "--enrich-bibliometrics",
                    ]
                )
            self.assertEqual(rc, 0)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_after = list(csv.DictReader(handle))
            with (proj / "search_log.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sl_after = list(csv.DictReader(handle))
            with (proj / "bibliometrics.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                bm_after = list(csv.DictReader(handle))

        self.assertEqual(len(sc_after), 4)
        self.assertEqual({r["search_method"] for r in sl_after}, {"backward_snowball", "forward_snowball"})
        self.assertEqual(bm_after[0]["conference_tier"], "CCF-A")
        self.assertEqual(bm_after[0]["citation_count"], "33")
        self.assertEqual(bm_after[0]["bibliometric_status"], "verified")
        # Workshop must NOT receive a main-track CCF-A tier
        self.assertEqual(bm_after[1]["conference_tier"], "")
        self.assertEqual(bm_after[1]["citation_count"], "4")
        self.assertEqual(bm_after[1]["bibliometric_status"], "partial")

    def test_openalex_429_falls_back_to_crossref_for_query_snowball_and_bibliometrics(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "oa429-crossref-fallback"
            self._init_project(proj)

            def fake_get(url: str, **kwargs):
                if "api.openalex.org" in url:
                    return 429, None, "HTTP 429: OpenAlex shared IP daily budget exhausted"
                if "api.crossref.org/works?" in url and "query=" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "total-results": 1,
                                "items": [
                                    {
                                        "DOI": "10.1109/CVPR.2025.777",
                                        "title": ["Crossref Fallback Spacecraft Pose Paper"],
                                        "type": "proceedings-article",
                                        "container-title": ["CVPR"],
                                        "published": {"date-parts": [[2025]]},
                                        "author": [{"given": "Lin", "family": "Chen"}],
                                        "is-referenced-by-count": 28,
                                    }
                                ],
                            }
                        }
                    ), None
                if "api.crossref.org/works/10.1109%2FCVPR.2025.777" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "DOI": "10.1109/CVPR.2025.777",
                                "title": ["Crossref Fallback Spacecraft Pose Paper"],
                                "reference": [{"DOI": "10.2514/1.A35999"}],
                            }
                        }
                    ), None
                if "api.crossref.org/works?" in url and "filter=doi%3A10.2514%2F1.A35999" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "items": [
                                    {
                                        "DOI": "10.2514/1.A35999",
                                        "title": ["Referenced Spacecraft Benchmark"],
                                        "type": "journal-article",
                                        "container-title": ["Journal of Spacecraft and Rockets"],
                                        "published": {"date-parts": [[2024]]},
                                        "author": [{"given": "Tae Ha", "family": "Park"}],
                                        "is-referenced-by-count": 61,
                                    }
                                ]
                            }
                        }
                    ), None
                if "api.crossref.org/works?" in url and "filter=doi%3A10.1109%2FCVPR.2025.777" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "items": [
                                    {
                                        "DOI": "10.1109/CVPR.2025.777",
                                        "title": ["Crossref Fallback Spacecraft Pose Paper"],
                                        "type": "proceedings-article",
                                        "container-title": ["CVPR"],
                                        "published": {"date-parts": [[2025]]},
                                        "author": [{"given": "Lin", "family": "Chen"}],
                                        "is-referenced-by-count": 28,
                                    }
                                ]
                            }
                        }
                    ), None
                return 404, None, "not_found"

            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_get), redirect_stdout(io.StringIO()):
                rc1 = lit_search.main([str(proj), "--query", "spacecraft pose", "--sources", "openalex"])
            self.assertEqual(rc1, 0)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc = list(csv.DictReader(handle))
            self.assertEqual(len(sc), 1)
            sc[0]["pass_a_decision"] = "keep"
            sc[0]["pass_b_decision"] = "keep"
            sc[0]["final_decision"] = "keep"
            write_csv(proj, "screening.csv", sc)

            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_get), redirect_stdout(io.StringIO()):
                rc2 = lit_search.main([str(proj), "--snowball-from", "R01", "--enrich-bibliometrics"])
            self.assertEqual(rc2, 0)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_after = list(csv.DictReader(handle))
            with (proj / "bibliometrics.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                bm_after = list(csv.DictReader(handle))

        self.assertEqual(len(sc_after), 2)
        self.assertEqual(bm_after[0]["conference_tier"], "CCF-A")
        self.assertEqual(bm_after[0]["citation_count"], "28")
        self.assertEqual(bm_after[0]["citation_source"], "Crossref")
        self.assertEqual(bm_after[0]["bibliometric_status"], "verified")


class MigrateV2ToV3Tests(unittest.TestCase):
    def test_migrate_v2_project_losslessly_and_pass_strict_lint(self) -> None:
        with temporary_directory() as directory:
            v2_dir = Path(directory) / "legacy-v2-proj"
            v3_dir = Path(directory) / "migrated-v3-proj"
            v2_dir.mkdir(parents=True)

            v2_screening_cols = [
                "record_id", "study_id", "title", "authors", "year", "venue", "document_type",
                "doi", "source_url", "candidate_source", "retrieval_date", "version_relation",
                "pass_a_decision", "pass_a_reason", "pass_b_decision", "screening_reason",
                "full_text_status", "final_decision",
            ]
            v2_evidence_cols = [
                "record_id", "study_id", "ref_no", "cite_key", "title", "authors", "year", "venue",
                "doi", "technical_route", "research_question", "study_type", "datasets", "method",
                "comparators", "outcomes", "key_findings", "limitations", "review_relevance",
                "evidence_strength", "evidence_direction", "evidence_checked", "evidence_locator",
                "methodological_quality", "quality_flags", "comparison_validity", "citable_claim", "source_url",
            ]
            v2_search_cols = [
                "search_id", "search_mode", "source", "query_or_seed", "search_date",
                "start_year", "end_year", "filters", "hit_count", "records_exported_or_added",
                "stopping_rule_note", "notes",
            ]
            v2_cmp_cols = [
                "comparison_id", "ref_a", "ref_b", "target_outcome", "dataset", "split",
                "metric", "adaptation_protocol", "extra_data_comparable", "model_scale_comparable",
                "comparison_validity", "reason",
            ]
            v2_bib_cols = [
                "record_id", "study_id", "ref_no", "venue", "venue_type",
                "journal_impact_factor", "impact_factor_year", "impact_factor_source",
                "cas_quartile", "cas_quartile_year", "cas_quartile_source",
                "conference_tier", "conference_tier_source", "citation_count",
                "citation_source", "citation_as_of", "bibliometric_status", "notes",
            ]

            write_raw_csv(
                v2_dir / "screening.csv",
                v2_screening_cols,
                [
                    {
                        "record_id": "R01", "study_id": "S01", "title": "ICLR OpenReview Study",
                        "authors": "",  # Intentionally blank to test backfill from v2 evidence_table!
                        "year": "2025", "venue": "ICLR", "document_type": "conference paper",
                        "doi": "", "source_url": "https://openreview.net/forum?id=iclr25abc",
                        "candidate_source": "Q01 OpenReview", "retrieval_date": "2026-06-01",
                        "version_relation": "independent", "pass_a_decision": "keep",
                        "pass_a_reason": "Relevant", "pass_b_decision": "keep",
                        "screening_reason": "Open PDF", "full_text_status": "full_text", "final_decision": "keep",
                    },
                    {
                        "record_id": "R02", "study_id": "S02", "title": "arXiv Empirical Study",
                        "authors": "Mei Wang", "year": "2026", "venue": "arXiv",
                        "document_type": "preprint", "doi": "10.48550/arXiv.2601.04321",
                        "source_url": "https://arxiv.org/abs/2601.04321",
                        "candidate_source": "Q01 arXiv", "retrieval_date": "2026-06-01",
                        "version_relation": "independent", "pass_a_decision": "keep",
                        "pass_a_reason": "Relevant", "pass_b_decision": "keep",
                        "screening_reason": "Bounded abstract", "full_text_status": "abstract_only", "final_decision": "keep",
                    },
                ],
            )
            write_raw_csv(
                v2_dir / "evidence_table.csv",
                v2_evidence_cols,
                [
                    {
                        "record_id": "R01", "study_id": "S01", "ref_no": "[1]", "cite_key": "chen2025iclr",
                        "title": "ICLR OpenReview Study", "authors": "Lin Chen; Priya Nair",
                        "year": "2025", "venue": "ICLR", "doi": "",
                        "technical_route": "Route-1", "datasets": "Bench-A",
                        "method": "Contrastive encoder trained on Bench-A.",
                        "comparators": "ResNet-50", "outcomes": "Top-1 (%)",
                        "key_findings": "Reaches 88.4% Top-1 accuracy.",
                        "limitations": "Single dataset.", "evidence_strength": "strong",
                        "evidence_direction": "supportive", "evidence_checked": "Full PDF.",
                        "evidence_locator": "Sec. 4, Table 1, p. 5",
                        "methodological_quality": "higher",  # Legacy v2 enum -> must normalize to 'high'
                        "comparison_validity": "partially_comparable",
                        "citable_claim": "Contrastive encoding reaches 88.4% on Bench-A.",
                        "source_url": "https://openreview.net/forum?id=iclr25abc",
                    },
                    {
                        "record_id": "R02", "study_id": "S02", "ref_no": "[2]", "cite_key": "wang2026arxiv",
                        "title": "arXiv Empirical Study", "authors": "Mei Wang",
                        "year": "2026", "venue": "arXiv", "doi": "10.48550/arXiv.2601.04321",
                        "technical_route": "Route-1", "datasets": "Bench-B",
                        "method": "Sparse adapter fine-tuning.",
                        "comparators": "LoRA", "outcomes": "Latency (ms)",
                        "key_findings": "Cuts latency by 22% in abstract benchmark.",
                        "limitations": "Preprint abstract.", "evidence_strength": "partial",
                        "evidence_direction": "supportive",
                        "evidence_checked": "verified: Abstract latency gain. not_verified: Full hyperparams.",
                        "evidence_locator": "arXiv abstract",
                        "methodological_quality": "moderate",
                        "comparison_validity": "partially_comparable",
                        "citable_claim": "Bounded preprint evidence shows 22% lower latency.",
                        "source_url": "https://arxiv.org/abs/2601.04321",
                    },
                ],
            )
            write_raw_csv(
                v2_dir / "search_log.csv",
                v2_search_cols,
                [
                    {
                        "search_id": "Q01", "search_mode": "targeted", "source": "OpenReview & arXiv",
                        "query_or_seed": "contrastive adapter", "search_date": "2026-06-01",
                        "start_year": "2025", "end_year": "2026", "records_exported_or_added": "R01-R02",
                        "stopping_rule_note": "Saturation",
                    }
                ],
            )
            write_raw_csv(
                v2_dir / "comparison_matrix.csv",
                v2_cmp_cols,
                [
                    {
                        "comparison_id": "CMP01", "ref_a": "[1]", "ref_b": "[2]",
                        "target_outcome": "Accuracy vs latency", "dataset": "Bench-A vs Bench-B",
                        "split": "official test", "metric": "Top-1 / ms",
                        "adaptation_protocol": "zero-shot vs adapter",
                        "extra_data_comparable": "no", "model_scale_comparable": "no",
                        "comparison_validity": "not_comparable", "reason": "Different tasks",
                    }
                ],
            )
            write_csv(v2_dir, "conflict_matrix.csv", [])
            write_csv(
                v2_dir,
                "evidence_matrix_by_route.csv",
                [
                    {
                        **empty_row("evidence_matrix_by_route.csv"),
                        "route_id": "T01", "technical_route": "Route-1", "included_refs": "[1], [2]",
                        "confidence": "higher",  # Legacy v2 enum -> must normalize to 'high'
                    }
                ],
            )
            write_csv(
                v2_dir,
                "claim_registry.csv",
                [
                    {
                        **empty_row("claim_registry.csv"),
                        "claim_id": "C01", "claim_type": "route",
                        "claim": "Route-1 balances accuracy and latency.",
                        "supporting_refs": "[1], [2]",
                        "confidence": "higher",
                        "partial_dependency": "moderate",  # Legacy v2 enum -> must normalize to 'medium'
                        "sensitivity_without_partial": "Dropping [2] leaves Bench-A accuracy intact.",
                        "evidence_locators": "[1] Table 1, p. 5; [2] abstract",
                        "draft_section": "3",
                    }
                ],
            )
            (v2_dir / "claim_confidence.csv").write_text("claim_id,claim\nC01,Old table\n", encoding="utf-8")
            write_raw_csv(
                v2_dir / "bibliometrics.csv",
                v2_bib_cols,
                [
                    {"record_id": "R01", "study_id": "S01", "ref_no": "[1]", "venue": "ICLR", "venue_type": "conference", "bibliometric_status": "not_verified"},
                    {"record_id": "R02", "study_id": "S02", "ref_no": "[2]", "venue": "arXiv", "venue_type": "preprint", "bibliometric_status": "not_verified"},
                ],
            )
            (v2_dir / "reference_map.csv").write_text("ref_no,record_id\n", encoding="utf-8")
            (v2_dir / "coverage_audit.csv").write_text("dimension,value\n", encoding="utf-8")
            (v2_dir / "metadata.json").write_text(
                json.dumps(
                    {
                        "name": "legacy-v2",
                        "topic": "Legacy V2 Migration",
                        "start_year": 2025,
                        "end_year": 2026,
                        "cutoff_date": "2026-12-31",
                        "final_year_complete": True,
                        "review_type": "structured evidence review",
                        "search_mode": "targeted",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            (v2_dir / "review_draft.md").write_text(
                "# Legacy V2 Migration\n\n"
                "## 2. Methods\n\nTargeted synthesis (not a systematic review).\n\n"
                "## 3. Synthesis\n\nStudies [1] and [2] examine Route-1.\n\n"
                "## References\n",
                encoding="utf-8",
            )

            mig_res = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "migrate_v2_to_v3.py"),
                    str(v2_dir),
                    "--output",
                    str(v3_dir),
                    "--ai-model",
                    "migrated-agent",
                ],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(mig_res.returncode, 0, mig_res.stderr)
            self.assertFalse((v3_dir / "claim_confidence.csv").exists())

            with (v3_dir / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                mig_sc = list(csv.DictReader(handle))
            with (v3_dir / "evidence_table.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                ev_reader = csv.DictReader(handle)
                ev_fields = list(ev_reader.fieldnames or [])
                mig_ev = list(ev_reader)
            with (v3_dir / "comparison_matrix.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                mig_cmp = list(csv.DictReader(handle))
            with (v3_dir / "claim_registry.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                mig_cl = list(csv.DictReader(handle))

            self.assertEqual(len(ev_fields), 21)
            self.assertEqual(mig_sc[0]["authors"], "Lin Chen; Priya Nair")
            self.assertEqual(mig_sc[0]["openreview_id"], "iclr25abc")
            self.assertEqual(mig_sc[1]["arxiv_id"], "2601.04321")
            self.assertEqual(mig_ev[0]["methodological_quality"], "high")
            self.assertEqual(mig_cmp[0]["split_or_design"], "official test")
            self.assertEqual(mig_cmp[0]["protocol_or_regime"], "zero-shot vs adapter")
            self.assertEqual(mig_cl[0]["confidence"], "high")
            self.assertEqual(mig_cl[0]["partial_dependency"], "medium")

            strict_code, strict_report = run_lint(v3_dir, strict=True)
            self.assertEqual(strict_code, 0, json.dumps(strict_report, indent=2))
            self.assertEqual(strict_report["summary"], {"errors": 0, "warnings": 0})


class AIDisclosureLintTests(unittest.TestCase):
    def test_missing_disclosure_warns_by_default_and_fails_under_strict(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "missing-disc"
            create_fixture(
                proj,
                draft="# Review\n\nStudy [1] demonstrates strong performance on the benchmark.\n\nMore prose here.\n",
            )
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            del meta["ai_assistance_disclosure"]
            (proj / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

            # Run 1: default mode -> warnings only, exit code 0, and must NOT mutate missing disclosure
            code_default, rep_default = run_lint(proj, strict=False)
            self.assertEqual(code_default, 0)
            self.assertEqual(rep_default["summary"]["errors"], 0)
            self.assertGreaterEqual(rep_default["summary"]["warnings"], 2)

            # Run 2: --strict mode on same project -> upgraded to errors, exit code 1
            code_strict, rep_strict = run_lint(proj, strict=True)
            self.assertEqual(code_strict, 1)
            self.assertGreaterEqual(rep_strict["summary"]["errors"], 2)
            err_files = {i["file"] for i in rep_strict["issues"] if i["severity"] == "error"}
            self.assertIn("metadata.json", err_files)
            self.assertIn("review_draft.md", err_files)


class PreReleaseP0RegressionTests(unittest.TestCase):
    def test_p0_1_arxiv_boolean_query_builder_and_html_unescape(self) -> None:
        self.assertEqual(
            lit_search.build_arxiv_search_query('"3D Gaussian" AND (SLAM OR odometry)'),
            'all:"3D Gaussian" AND (all:SLAM OR all:odometry)',
        )
        self.assertEqual(
            lit_search.build_arxiv_search_query('ti:"Gaussian Splatting" (SLAM OR mapping)'),
            'ti:"Gaussian Splatting" AND (all:SLAM OR all:mapping)',
        )
        self.assertEqual(
            lit_search.build_arxiv_search_query("3D Gaussian SLAM"),
            "all:3D AND all:Gaussian AND all:SLAM",
        )
        cr_parsed = lit_search.parse_crossref_work(
            {
                "DOI": "10.1109/CVPR.2024.001",
                "title": ["SplaTAM: Splat, Track &amp; Map 3D Gaussians"],
                "container-title": ["CVPR &amp; Workshops Excluded Check"],
                "type": "proceedings-article",
                "published": {"date-parts": [[2024]]},
            }
        )
        self.assertIsNotNone(cr_parsed)
        self.assertEqual(cr_parsed["title"], "SplaTAM: Splat, Track & Map 3D Gaussians")
        self.assertEqual(cr_parsed["venue"], "CVPR & Workshops Excluded Check")

    def test_p0_2_preprint_upgrade_in_place_and_crossref_local_citation_rerank(self) -> None:
        sc_rows: list[dict[str, str]] = []
        deduper = lit_search.CandidateDeduplicator(sc_rows)
        preprint = {
            "title": "SplaTAM: Splat, Track & Map 3D Gaussians for Dense RGB-D SLAM",
            "authors": "Nikhil Keetha; Jay Karhade",
            "year": "2023",
            "venue": "arXiv",
            "document_type": "preprint",
            "doi": "10.48550/arXiv.2312.02126",
            "arxiv_id": "2312.02126",
            "openreview_id": "",
            "source_url": "https://arxiv.org/abs/2312.02126",
            "is_retracted": False,
        }
        cvpr = {
            "title": "SplaTAM: Splat, Track & Map 3D Gaussians for Dense RGB-D SLAM",
            "authors": "Nikhil Keetha; Jay Karhade",
            "year": "2024",
            "venue": "CVPR",
            "document_type": "conference paper",
            "doi": "10.1109/CVPR52733.2024.02075",
            "arxiv_id": "2312.02126",
            "openreview_id": "",
            "source_url": "https://doi.org/10.1109/CVPR52733.2024.02075",
            "is_retracted": False,
        }
        added1 = lit_search.append_candidates([preprint], sc_rows, deduper, search_id="Q01", source_label="arXiv")
        added2 = lit_search.append_candidates([cvpr], sc_rows, deduper, search_id="Q02", source_label="Crossref")
        self.assertEqual(added1, ["R01"])
        self.assertEqual(added2, [])
        self.assertEqual(len(sc_rows), 1)
        self.assertEqual(sc_rows[0]["venue"], "CVPR")
        self.assertEqual(sc_rows[0]["document_type"], "conference paper")
        self.assertEqual(sc_rows[0]["doi"], "10.1109/CVPR52733.2024.02075")
        self.assertEqual(sc_rows[0]["arxiv_id"], "2312.02126")
        self.assertEqual(sc_rows[0]["year"], "2024")

        captured_urls: list[str] = []

        def fake_cr(url: str, **kwargs):
            captured_urls.append(url)
            return 200, json.dumps(
                {
                    "message": {
                        "total-results": 3,
                        "items": [
                            {"DOI": "10.1000/low", "title": ["Low Cited Paper"], "is-referenced-by-count": 5, "published": {"date-parts": [[2025]]}},
                            {"DOI": "10.1000/high", "title": ["High Cited Paper"], "is-referenced-by-count": 90, "published": {"date-parts": [[2025]]}},
                            {"DOI": "10.1000/mid", "title": ["Mid Cited Paper"], "is-referenced-by-count": 25, "published": {"date-parts": [[2025]]}},
                        ],
                    }
                }
            ), None

        with mock.patch.object(lit_search, "http_get_text", side_effect=fake_cr):
            items, _, err = lit_search.search_crossref(
                "3D Gaussian SLAM",
                start_year=2024,
                end_year=2026,
                max_results=2,
                sort_by="citations",
                headers={},
                mailto=None,
                timeout=5,
            )
        self.assertIsNone(err)
        self.assertNotIn("sort=is-referenced-by-count", captured_urls[0])
        self.assertEqual([it["doi"] for it in items], ["10.1000/high", "10.1000/mid"])

    def test_p0_3_ccf_conference_tier_precision_and_recall(self) -> None:
        from scripts.schema import match_ccf_conference_tier

        cases = [
            ("Findings of the Association for Computational Linguistics: ACL 2025", "conference", ""),
            ("Findings of the Association for Computational Linguistics: EMNLP 2025", "conference", ""),
            ("International Conference on Fast Machine Learning Systems", "conference", ""),
            ("International Symposium on Medical Training in VR", "conference", ""),
            ("CHI 2025 Extended Abstracts", "conference", ""),
            ("USENIX FAST 2025", "conference", "CCF-A"),
            ("IEEE VR 2025", "conference", "CCF-A"),
            ("Proceedings of the Thirty-Fifth International Joint Conference on Artificial Intelligence", "conference", "CCF-A"),
            ("AAAI Conference on Artificial Intelligence", "conference", "CCF-A"),
            ("IEEE International Conference on Multimedia and Expo (ICME)", "conference", "CCF-B"),
            ("IEEE/RSJ International Conference on Intelligent Robots and Systems", "conference", "CCF-B"),
        ]
        for venue, vtype, expected in cases:
            got, _ = match_ccf_conference_tier(venue, vtype)
            self.assertEqual(got, expected, f"Mismatch for venue={venue!r}")

    def test_p0_4_p0_5_p0_7_strict_disclosure_citation_gate_sync_drift_grade_and_backticks(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "p0-lint-gates"
            create_fixture(
                proj,
                draft=(
                    "# AI-Assisted Code Generation Review\n\n"
                    "## 2. Methods\n\n"
                    "This is a targeted evidence review, not a systematic review.\n\n"
                    "## 4. Synthesis\n\n"
                    "Empirical studies evaluate AI-assisted coding accuracy `[1]`.\n\n"
                    "## References\n\n"
                    "[1] Author (2025).\n"
                ),
            )
            # Add a second kept record so uncited + backtick hint triggers cleanly
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_rows = list(csv.DictReader(handle))
            with (proj / "evidence_table.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                ev_rows = list(csv.DictReader(handle))
            with (proj / "reference_map.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                rm_rows = list(csv.DictReader(handle))
            sc2 = dict(sc_rows[0], record_id="R02", study_id="S02", title="Second Study", doi="10.1000/second.2025")
            ev2 = dict(ev_rows[0], record_id="R02", ref_no="[2]", cite_key="author2025b", methodological_quality="low")
            ev_rows[0]["methodological_quality"] = "low"
            rm2 = dict(rm_rows[0], record_id="R02", study_id="S02", ref_no="[2]", cite_key="author2025b", title="Stale Title", doi="10.1000/second.2025")
            write_csv(proj, "screening.csv", [sc_rows[0], sc2])
            write_csv(proj, "evidence_table.csv", [ev_rows[0], ev2])
            write_csv(proj, "reference_map.csv", [rm_rows[0], rm2])
            write_csv(
                proj,
                "claim_registry.csv",
                [
                    {
                        **empty_row("claim_registry.csv"),
                        "claim_id": "C01",
                        "claim_type": "route",
                        "claim": "Low-quality studies allegedly warrant high confidence.",
                        "supporting_refs": "[1], [2]",
                        "confidence": "high",
                        "partial_dependency": "none",
                        "sensitivity_without_partial": "No partial studies.",
                        "evidence_locators": "[1] Table 1, p. 4; [2] Table 2, p. 5",
                        "draft_section": "4",
                    }
                ],
            )
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            meta["ai_assistance_disclosure"]["model_or_agent"] = "TBD"
            meta["candidate_count"] = 1  # Stale vs 2 rows in screening.csv
            (proj / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            (proj / "citation_verification_report.json").write_text(
                json.dumps(
                    {
                        "status": "fail",
                        "summary": {"total": 2, "verified": 1, "retracted": 1, "title_mismatch_chimera": 0, "not_found": 0},
                        "records": [
                            {"record_id": "R01", "status": "retracted"},
                            {"record_id": "R02", "status": "verified"},
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            code_strict, rep_strict = run_lint(proj, strict=True)
            self.assertEqual(code_strict, 1)
            err_msgs = [i["message"] for i in rep_strict["issues"] if i["severity"] == "error"]
            warn_msgs = [i["message"] for i in rep_strict["issues"] if i["severity"] == "warning"]

            # V3-06: topic keyword "AI-assisted coding" must NOT spoof disclosure check
            self.assertTrue(any("lacks an AI assistance and human verification disclosure" in m for m in err_msgs))
            # V3-07: stub model_or_agent + failing citation_verification_report.json
            self.assertTrue(any("empty or stub ('TBD')" in m for m in err_msgs))
            self.assertTrue(any("R01:retracted" in m for m in err_msgs))
            # V3-08: stale reference_map & metadata counts upgraded to error under --strict
            self.assertTrue(any("R02 title differs from screening.csv" in m for m in err_msgs))
            self.assertTrue(any("candidate_count=1" in m for m in err_msgs))
            # V3-09: GRADE low-quality + high-confidence warning
            self.assertTrue(any("GRADE downgrade expected" in m for m in warn_msgs))
            # P0-7: backtick-wrapped citation hint
            self.assertTrue(any("backtick-wrapped citations" in m for m in warn_msgs))

    def test_p0_6_verify_citations_crossref_title_fallback_and_html_unescape(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "verify-cr-title-fallback"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "SplaTAM: Splat, Track & Map 3D Gaussians for Dense RGB-D SLAM",
                        "authors": "Nikhil Keetha; Jay Karhade",
                        "year": "2024",
                        "venue": "CVPR",
                        "doi": "",
                        "source_url": "https://openaccess.thecvf.com/content/CVPR2024/html/Keetha_SplaTAM_CVPR_2024_paper.html",
                        "final_decision": "keep",
                    }
                ],
            )

            def fake_http(url: str, **kwargs):
                if "api.openalex.org" in url:
                    return 429, None, "HTTP 429: Too Many Requests"
                if "api.crossref.org/works?query.bibliographic=" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "items": [
                                    {
                                        "DOI": "10.1109/CVPR52733.2024.02075",
                                        "title": ["SplaTAM: Splat, Track &amp; Map 3D Gaussians for Dense RGB-D SLAM"],
                                        "published": {"date-parts": [[2024]]},
                                        "author": [{"family": "Keetha"}],
                                    }
                                ]
                            }
                        }
                    ), None
                return 404, None, "not_found"

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http):
                rep = verify_citations.verify_project(proj)

        self.assertEqual(rep["status"], "pass")
        self.assertEqual(rep["summary"]["verified"], 1)
        self.assertEqual(rep["records"][0]["source"], "Crossref")
        self.assertEqual(rep["records"][0]["title_similarity"], 1.0)

    def test_v301_bare_arxiv_seed_resolution_similarity_guard_and_query_cleanup(self) -> None:
        captured: list[str] = []

        def fake_oa(url: str, **kwargs):
            captured.append(url)
            if "https://doi.org/10.48550%2FarXiv.2405.14831" in url:
                return 200, json.dumps({"id": "https://openalex.org/W42", "display_name": "HippoRAG"}), None
            if "search=" in url:
                return 200, json.dumps({"results": [{"id": "https://openalex.org/W99", "display_name": "Completely Unrelated LongMemEval Paper"}]}), None
            return 404, None, "not_found"

        with mock.patch.object(lit_search, "http_get_text", side_effect=fake_oa):
            work, err = lit_search.resolve_seed_to_openalex_work("2405.14831", [], headers={}, mailto=None, timeout=5)
            self.assertIsNone(err)
            self.assertEqual(work["id"], "https://openalex.org/W42")

            # Unindexed explicit arXiv ID must NOT fall through to fuzzy text search
            work_miss, err_miss = lit_search.resolve_seed_to_openalex_work("2599.99999", [], headers={}, mailto=None, timeout=5)
            self.assertIsNone(work_miss)
            self.assertEqual(err_miss, "seed_not_found")

            # Unrelated title match (<0.85 similarity) must be rejected
            work_bad, err_bad = lit_search.resolve_seed_to_openalex_work("GraphRAG Multi-Hop Retrieval Study", [], headers={}, mailto=None, timeout=5)
            self.assertIsNone(work_bad)
            self.assertEqual(err_bad, "seed_not_found")

        # Full title arXiv query strips punctuation and lowercase stopwords while keeping boolean operators
        self.assertEqual(
            lit_search.build_arxiv_search_query("Beyond Static Retrieval: Opportunities and Pitfalls of Iterative Retrieval in GraphRAG"),
            "all:Beyond AND all:Static AND all:Retrieval AND all:Opportunities AND all:Pitfalls AND all:Iterative AND all:Retrieval AND all:GraphRAG",
        )
        self.assertEqual(
            lit_search.normalize_venue_casing("neural information processing systems"),
            "Neural Information Processing Systems",
        )
        self.assertEqual(lit_search.normalize_venue_casing("arXiv"), "arXiv")

    def test_v301_verify_citations_prioritizes_publisher_doi_over_arxiv_id(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "verify-pub-doi-first"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models",
                        "authors": "Bernal Jimenez Gutierrez; Yu Su",
                        "year": "2024",
                        "venue": "NeurIPS",
                        "doi": "10.52202/079017-1902",
                        "arxiv_id": "2405.14831",
                        "final_decision": "keep",
                    },
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "title": "Paper With Hallucinated Publisher DOI",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "CVPR",
                        "doi": "10.1109/FAKE.2025.99999",
                        "arxiv_id": "2405.14831",
                        "final_decision": "keep",
                    },
                ],
            )

            def fake_http(url: str, **kwargs):
                if "api.crossref.org/works/10.52202%2F079017-1902" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "DOI": "10.52202/079017-1902",
                                "title": ["HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models"],
                                "published": {"date-parts": [[2024]]},
                                "author": [{"family": "Gutierrez"}],
                            }
                        }
                    ), None
                if "api.crossref.org/works/10.1109%2FFAKE.2025.99999" in url:
                    return 404, None, None
                if "export.arxiv.org/api/query" in url:
                    raise AssertionError("arXiv should NOT bypass publisher DOI verification")
                return 404, None, "not_found"

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http):
                rep = verify_citations.verify_project(proj)

        by_id = {r["record_id"]: r for r in rep["records"]}
        self.assertEqual(by_id["R01"]["status"], "verified")
        self.assertEqual(by_id["R01"]["source"], "Crossref")
        self.assertEqual(by_id["R02"]["status"], "not_found")
        self.assertEqual(rep["status"], "fail")

    def test_v301_sensitivity_without_partial_exempt_when_zero_partial_studies(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "all-strong-claims"
            create_fixture(proj)
            claims = [
                {
                    **empty_row("claim_registry.csv"),
                    "claim_id": f"C0{i}",
                    "claim_type": "route",
                    "claim": f"Distinct claim {i} supported by full text.",
                    "supporting_refs": "[1]",
                    "confidence": "high",
                    "partial_dependency": "none",
                    "sensitivity_without_partial": "Not applicable (0 partial studies in project).",
                    "evidence_locators": f"[1] Table {i}, p. {i + 2}",
                }
                for i in (1, 2, 3)
            ]
            write_csv(proj, "claim_registry.csv", claims)

            code_strong, rep_strong = run_lint(proj)
            self.assertEqual(code_strong, 0)
            self.assertFalse(
                any("identical sensitivity_without_partial" in i["message"] for i in rep_strong["issues"])
            )

            # Once a partial study exists, identical sensitivity_without_partial text MUST warn again
            with (proj / "evidence_table.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                ev = list(csv.DictReader(handle))
            ev[0]["evidence_strength"] = "partial"
            ev[0]["evidence_checked"] = "verified: abstract. not_verified: full text."
            write_csv(proj, "evidence_table.csv", ev)
            _, rep_partial = run_lint(proj)
            self.assertTrue(
                any("identical sensitivity_without_partial" in i["message"] for i in rep_partial["issues"])
            )


class FetchOpenFulltextTests(unittest.TestCase):
    def test_arxiv_html_parser_extracts_sections_markdown_tables_and_figures(self) -> None:
        sample_html = """<!doctype html>
        <html>
          <head><title>GraphRAG Test Paper</title><style>.x{color:red;}</style></head>
          <body>
            <nav><p>Navigation Noise</p></nav>
            <h1>GraphRAG: Structured Multi-Hop Retrieval</h1>
            <div class="ltx_abstract"><p>We propose a linear memory graph for multi-hop QA.</p></div>
            <h2>1 Introduction</h2>
            <p>Multi-hop QA requires bridge entity discovery across documents.</p>
            <h2>2 Experiments</h2>
            <p>We evaluate on MuSiQue and 2WikiMultiHopQA.</p>
            <figure class="ltx_table">
              <figcaption>Table 1: Main comparison on MuSiQue (1,000 questions).</figcaption>
              <table>
                <tr><th>Method</th><th>R@5</th><th>F1</th></tr>
                <tr><td>Dense RAG</td><td>49.2</td><td>35.1</td></tr>
                <tr><td>GraphRAG</td><td>74.7</td><td>48.6</td></tr>
              </table>
            </figure>
            <figure class="ltx_figure">
              <figcaption>Figure 1: Architecture overview of the memory graph.</figcaption>
            </figure>
            <h2>References</h2>
            <p>Ref 1 should be stripped.</p>
          </body>
        </html>"""
        parsed = fetch_open_fulltext.parse_arxiv_html(sample_html)
        self.assertEqual(parsed["title"], "GraphRAG: Structured Multi-Hop Retrieval")
        self.assertIn("linear memory graph", parsed["abstract"])
        headings = [s["heading"] for s in parsed["sections"]]
        self.assertEqual(headings, ["1 Introduction", "2 Experiments"])
        self.assertEqual(len(parsed["tables"]), 1)
        self.assertIn("Table 1:", parsed["tables"][0]["caption"])
        md_tbl = fetch_open_fulltext.render_markdown_table(parsed["tables"][0]["rows"])
        self.assertIn("| GraphRAG | 74.7 | 48.6 |", md_tbl)
        self.assertEqual(len(parsed["figures"]), 1)
        self.assertIn("Architecture overview", parsed["figures"][0])

    def test_fetch_cli_caches_cards_updates_screening_status_and_handles_abstract_fallback(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "fetch-cli"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "Open HTML Paper",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "NeurIPS",
                        "arxiv_id": "2501.00001",
                        "full_text_status": "not_checked",
                        "final_decision": "keep",
                    },
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "title": "Legacy Paper Without HTML",
                        "authors": "Bob Chen",
                        "year": "2024",
                        "venue": "arXiv",
                        "arxiv_id": "2401.00002",
                        "full_text_status": "not_checked",
                        "final_decision": "keep",
                    },
                ],
            )

            def fake_bytes(url: str, **kwargs):
                if "arxiv.org/html/2501.00001" in url:
                    html_doc = (
                        "<html><body><h1>Open HTML Paper</h1>"
                        "<div class='ltx_abstract'><p>Abstract text.</p></div>"
                        "<h2>1 Method</h2><p>Method details here.</p>"
                        "<figure class='ltx_table'><figcaption>Table 1: Results</figcaption>"
                        "<table><tr><th>Model</th><th>Score</th></tr><tr><td>Ours</td><td>91.2</td></tr></table>"
                        "</figure></body></html>"
                    ).encode("utf-8")
                    return 200, html_doc, "text/html", None
                if "arxiv.org/html/2401.00002" in url:
                    return 404, None, None, "not_found"
                if "export.arxiv.org/api/query?id_list=2401.00002" in url:
                    xml_doc = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">'
                        "<entry><title>Legacy Paper Without HTML</title>"
                        "<summary>Fallback abstract from arXiv API.</summary>"
                        "<arxiv:comment>Accepted to ICML 2024</arxiv:comment>"
                        "</entry></feed>"
                    ).encode("utf-8")
                    return 200, xml_doc, "application/atom+xml", None
                return 404, None, None, "not_found"

            buf = io.StringIO()
            with mock.patch.object(fetch_open_fulltext, "http_get_bytes", side_effect=fake_bytes), \
                 mock.patch.object(fetch_open_fulltext, "detect_pdf_engine", return_value=None), \
                 redirect_stdout(buf):
                rc = fetch_open_fulltext.main([str(proj), "--update-screening-status"])

            self.assertEqual(rc, 0)
            manifest = json.loads(buf.getvalue())
            self.assertEqual(manifest["summary"]["full_text"], 1)
            self.assertEqual(manifest["summary"]["abstract_only"], 1)
            r01_card = (proj / "_fulltext_cache" / "R01.md").read_text(encoding="utf-8")
            r02_card = (proj / "_fulltext_cache" / "R02.md").read_text(encoding="utf-8")
            self.assertIn("| Ours | 91.2 |", r01_card)
            self.assertIn("Accepted to ICML 2024", r02_card)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_after = {r["record_id"]: r for r in csv.DictReader(handle)}
            self.assertEqual(sc_after["R01"]["full_text_status"], "full_text")
            self.assertEqual(sc_after["R02"]["full_text_status"], "abstract_only")
            meta_after = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertIn("fetch_open_fulltext.py", meta_after["ai_assistance_disclosure"]["verification_tools_run"])


class UpsertRecordsTests(unittest.TestCase):
    def test_upsert_partial_patch_jsonl_strict_enums_unknown_col_and_dry_run(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "upsert-test"
            create_fixture(proj)

            # 1. Partial patch on R01 preserves title/authors/doi while updating pass_a_reason, plus inserts R02 via JSONL
            jsonl_path = proj / "patch.jsonl"
            jsonl_path.write_text(
                json.dumps({"record_id": "R01", "pass_a_reason": "Updated via upsert"}) + "\n"
                + json.dumps({
                    "record_id": "R02",
                    "study_id": "S02",
                    "title": "中文测试文献",
                    "authors": "Zhang Wei",
                    "year": "2026",
                    "final_decision": "keep",
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            # Dry-run should not mutate file
            rc_dry, rep_dry = upsert_records.upsert_table(
                proj,
                table="screening.csv",
                incoming=upsert_records.parse_input_records(jsonl_path.read_text(encoding="utf-8")),
                dry_run=True,
            )
            self.assertEqual(rc_dry, 0)
            self.assertEqual(rep_dry["updated"], 1)
            self.assertEqual(rep_dry["inserted"], 1)
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 1)

            # Real CLI write
            res = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "upsert_records.py"),
                    str(proj),
                    "--table",
                    "screening.csv",
                    "--input",
                    str(jsonl_path),
                    "--strict-enums",
                ],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["updated"], 1)
            self.assertEqual(out["inserted"], 1)
            # Verify UTF-8 BOM + preserved original title on R01
            raw_bytes = (proj / "screening.csv").read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                rows = {r["record_id"]: r for r in csv.DictReader(handle)}
            self.assertEqual(rows["R01"]["title"], "Fixture study")
            self.assertEqual(rows["R01"]["pass_a_reason"], "Updated via upsert")
            self.assertEqual(rows["R02"]["title"], "中文测试文献")

            # 2. Unknown column typo is rejected by default
            rc_typo, rep_typo = upsert_records.upsert_table(
                proj,
                table="evidence_table.csv",
                incoming=[{"record_id": "R01", "evid_strength": "strong"}],
            )
            self.assertEqual(rc_typo, 1)
            self.assertTrue(any("unknown columns" in e for e in rep_typo["errors"]))

            # 3. Invalid enum rejected under --strict-enums
            rc_enum, rep_enum = upsert_records.upsert_table(
                proj,
                table="evidence_table.csv",
                incoming=[{"record_id": "R01", "evidence_strength": "super_strong"}],
                strict_enums=True,
            )
            self.assertEqual(rc_enum, 1)
            self.assertTrue(any("invalid enum" in e for e in rep_enum["errors"]))

    def test_upsert_stdin_and_append_duplicate_pk_guard(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "upsert-stdin"
            create_fixture(proj)
            payload = json.dumps({"claim_id": "C99", "claim_type": "route", "claim": "Stdin claim", "confidence": "high"})
            res = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts" / "upsert_records.py"),
                    str(proj),
                    "--table",
                    "claim_registry.csv",
                    "--stdin",
                    "--strict-enums",
                ],
                input=payload,
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["inserted"], 1)

            # Append mode rejects duplicate primary key
            rc_dup, rep_dup = upsert_records.upsert_table(
                proj,
                table="claim_registry.csv",
                incoming=[{"claim_id": "C99", "claim": "Duplicate"}],
                mode="append",
            )
            self.assertEqual(rc_dup, 1)
            self.assertTrue(any("already exists" in e for e in rep_dup["errors"]))


class UpgradePreprintsTests(unittest.TestCase):
    def test_upgrade_preprints_openalex_and_crossref_fallback_preserves_decisions_and_dry_run(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "upgrade-preprints"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "From RAG to Memory: Non-Parametric Continual Learning for Large Language Models",
                        "authors": "Bernal Jimenez Gutierrez; Yu Su",
                        "year": "2025",
                        "venue": "arXiv",
                        "document_type": "preprint",
                        "doi": "10.48550/arXiv.2502.14802",
                        "arxiv_id": "2502.14802",
                        "source_url": "https://arxiv.org/abs/2502.14802",
                        "candidate_source": "Q01 arXiv",
                        "pass_a_decision": "keep",
                        "pass_b_decision": "keep",
                        "full_text_status": "full_text",
                        "final_decision": "keep",
                    },
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "title": "PathRAG: Pruning Graph-based Retrieval Augmented Generation with Relational Paths",
                        "authors": "Boyu Chen; Cheng Yang",
                        "year": "2025",
                        "venue": "arXiv",
                        "document_type": "preprint",
                        "doi": "10.48550/arXiv.2502.14902",
                        "arxiv_id": "2502.14902",
                        "source_url": "https://arxiv.org/abs/2502.14902",
                        "candidate_source": "Q01 arXiv",
                        "final_decision": "",
                    },
                ],
            )

            def fake_http(url: str, **kwargs):
                if "api.openalex.org/works?" in url and "From+RAG+to+Memory" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "id": "https://openalex.org/W202",
                                    "display_name": "From RAG to Memory: Non-Parametric Continual Learning for Large Language Models",
                                    "publication_year": 2025,
                                    "type": "proceedings-article",
                                    "doi": "",
                                    "is_retracted": False,
                                    "authorships": [{"author": {"display_name": "Bernal Jimenez Gutierrez"}}],
                                    "primary_location": {
                                        "landing_page_url": "https://proceedings.mlr.press/v267/gutierrez25a.html",
                                        "source": {"display_name": "international conference on machine learning", "type": "conference"},
                                    },
                                }
                            ]
                        }
                    ), None
                if "api.openalex.org/works?" in url and "PathRAG" in url:
                    return 429, None, "HTTP 429: OpenAlex shared IP daily budget exhausted"
                if "api.crossref.org/works?" in url and "PathRAG" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "total-results": 1,
                                "items": [
                                    {
                                        "DOI": "10.1609/aaai.v40i36.40268",
                                        "title": ["PathRAG: Pruning Graph-based Retrieval Augmented Generation with Relational Paths"],
                                        "type": "proceedings-article",
                                        "container-title": ["Proceedings of the AAAI Conference on Artificial Intelligence"],
                                        "published": {"date-parts": [[2026]]},
                                        "author": [{"given": "Boyu", "family": "Chen"}],
                                    }
                                ],
                            }
                        }
                    ), None
                return 404, None, "not_found"

            # Dry-run leaves screening.csv untouched
            buf_dry = io.StringIO()
            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_http), redirect_stdout(buf_dry):
                rc_dry = lit_search.main([str(proj), "--upgrade-preprints", "--dry-run"])
            self.assertEqual(rc_dry, 0)
            self.assertEqual(json.loads(buf_dry.getvalue())["preprint_upgrades"]["upgraded_count"], 2)
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle))[0]["venue"], "arXiv")

            # Live upgrade mutates screening.csv while preserving arxiv_id & final_decision
            buf_live = io.StringIO()
            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_http), redirect_stdout(buf_live):
                rc_live = lit_search.main([str(proj), "--upgrade-preprints"])
            self.assertEqual(rc_live, 0)
            payload = json.loads(buf_live.getvalue())
            self.assertEqual(payload["preprint_upgrades"]["upgraded_count"], 2)

            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                rows = {r["record_id"]: r for r in csv.DictReader(handle)}

            self.assertEqual(rows["R01"]["venue"], "International Conference on Machine Learning")
            self.assertEqual(rows["R01"]["document_type"], "conference paper")
            self.assertEqual(rows["R01"]["doi"], "")
            self.assertEqual(rows["R01"]["arxiv_id"], "2502.14802")
            self.assertEqual(rows["R01"]["final_decision"], "keep")
            self.assertEqual(rows["R01"]["full_text_status"], "full_text")

            self.assertEqual(rows["R02"]["venue"], "Proceedings of the AAAI Conference on Artificial Intelligence")
            self.assertEqual(rows["R02"]["year"], "2026")
            self.assertEqual(rows["R02"]["doi"], "10.1609/aaai.v40i36.40268")
            self.assertEqual(rows["R02"]["arxiv_id"], "2502.14902")


class V311PolishRegressionTests(unittest.TestCase):
    def test_v311_latexml_figure_scoped_table_captions_never_shift_across_figures(self) -> None:
        sample_html = """<!doctype html>
        <html><body>
          <h1>Multi-Table Paper</h1>
          <figure class="ltx_table">
            <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
          </figure>
          <figure class="ltx_table">
            <figcaption>Table 2: Bottom-captioned setup after an uncaptioned layout table.</figcaption>
            <table><tr><th>Metric</th><th>Val</th></tr><tr><td>Acc</td><td>88.5</td></tr></table>
          </figure>
          <figure class="ltx_table">
            <table><tr><th>Model</th><th>Score</th></tr><tr><td>Ours</td><td>94.2</td></tr></table>
            <figcaption>Table 3: Main results with caption below table.</figcaption>
          </figure>
        </body></html>"""
        parsed = fetch_open_fulltext.parse_arxiv_html(sample_html)
        self.assertEqual(len(parsed["tables"]), 3)
        self.assertEqual(parsed["tables"][0]["caption"], "")
        self.assertIn("Table 2:", parsed["tables"][1]["caption"])
        self.assertEqual(parsed["tables"][1]["rows"][1], ["Acc", "88.5"])
        self.assertIn("Table 3:", parsed["tables"][2]["caption"])
        self.assertEqual(parsed["tables"][2]["rows"][1], ["Ours", "94.2"])

    def test_v311_non_arxiv_paywalled_doi_abstract_fallback_crossref_and_openalex(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "doi-abstract-fallback"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "IEEE RA-L Crossref Abstract Paper",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "IEEE Robotics and Automation Letters",
                        "document_type": "journal paper",
                        "doi": "10.1109/LRA.2025.100001",
                        "full_text_status": "not_checked",
                        "final_decision": "keep",
                    },
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "title": "IEEE RA-L OpenAlex Inverted Abstract Paper",
                        "authors": "Bob Chen",
                        "year": "2025",
                        "venue": "IEEE Robotics and Automation Letters",
                        "document_type": "journal paper",
                        "doi": "10.1109/LRA.2025.100002",
                        "full_text_status": "not_checked",
                        "final_decision": "keep",
                    },
                ],
            )

            def fake_bytes(url: str, **kwargs):
                if "api.crossref.org/works/10.1109%2FLRA.2025.100001" in url:
                    return 200, json.dumps(
                        {
                            "message": {
                                "title": ["IEEE RA-L Crossref Abstract Paper"],
                                "abstract": "<jats:p>We achieve 92.4% grasping success on real hardware.</jats:p>",
                            }
                        }
                    ).encode("utf-8"), "application/json", None
                if "api.crossref.org/works/10.1109%2FLRA.2025.100002" in url:
                    return 200, json.dumps({"message": {"title": ["No Crossref Abstract"]}}).encode("utf-8"), "application/json", None
                if "api.openalex.org/works/https://doi.org/10.1109%2FLRA.2025.100002" in url:
                    return 200, json.dumps(
                        {
                            "display_name": "IEEE RA-L OpenAlex Inverted Abstract Paper",
                            "abstract_inverted_index": {"Reconstructed": [0], "official": [1], "abstract.": [2]},
                        }
                    ).encode("utf-8"), "application/json", None
                return 404, None, None, "not_found"

            buf = io.StringIO()
            with mock.patch.object(fetch_open_fulltext, "http_get_bytes", side_effect=fake_bytes), \
                 mock.patch.object(fetch_open_fulltext, "detect_pdf_engine", return_value=None), \
                 redirect_stdout(buf):
                rc = fetch_open_fulltext.main([str(proj), "--update-screening-status"])

            self.assertEqual(rc, 0)
            manifest = json.loads(buf.getvalue())
            self.assertEqual(manifest["summary"]["abstract_only"], 2)
            self.assertIn("92.4% grasping success", (proj / "_fulltext_cache" / "R01.md").read_text(encoding="utf-8"))
            self.assertIn("Reconstructed official abstract.", (proj / "_fulltext_cache" / "R02.md").read_text(encoding="utf-8"))
            with (proj / "screening.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                sc_after = {r["record_id"]: r for r in csv.DictReader(handle)}
            self.assertEqual(sc_after["R01"]["full_text_status"], "abstract_only")
            self.assertEqual(sc_after["R02"]["full_text_status"], "abstract_only")

    def test_v311_upgrade_preprints_only_kept_records_outside_window_and_duplicate_venue_fold(self) -> None:
        self.assertEqual(
            lit_search.normalize_venue_casing(
                "IEEE Computer Society Conference on Computer Vision and Pattern Recognition/Proceedings"
                " - IEEE Computer Society Conference on Computer Vision and Pattern Recognition/Proceedings"
            ),
            "IEEE Computer Society Conference on Computer Vision and Pattern Recognition",
        )
        with temporary_directory() as directory:
            proj = Path(directory) / "upgrade-scoped"
            create_fixture(proj)
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            meta["start_year"] = 2024
            meta["end_year"] = 2025
            (proj / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "Kept Preprint Upgraded To 2026 Journal",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "arXiv",
                        "document_type": "preprint",
                        "doi": "10.48550/arXiv.2509.00001",
                        "arxiv_id": "2509.00001",
                        "final_decision": "keep",
                    },
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R02",
                        "study_id": "S02",
                        "title": "Excluded Preprint Should Be Skipped",
                        "authors": "Bob Chen",
                        "year": "2025",
                        "venue": "arXiv",
                        "document_type": "preprint",
                        "doi": "10.48550/arXiv.2509.00002",
                        "arxiv_id": "2509.00002",
                        "final_decision": "exclude",
                    },
                ],
            )
            queried: list[str] = []

            def fake_http(url: str, **kwargs):
                queried.append(url)
                if "Kept+Preprint" in url:
                    return 200, json.dumps(
                        {
                            "results": [
                                {
                                    "display_name": "Kept Preprint Upgraded To 2026 Journal",
                                    "publication_year": 2026,
                                    "type": "article",
                                    "doi": "https://doi.org/10.1016/j.eswa.2026.999999",
                                    "is_retracted": False,
                                    "authorships": [{"author": {"display_name": "Alice Smith"}}],
                                    "primary_location": {"source": {"display_name": "Expert Systems with Applications", "type": "journal"}},
                                }
                            ]
                        }
                    ), None
                return 404, None, "not_found"

            buf = io.StringIO()
            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_http), redirect_stdout(buf):
                rc = lit_search.main([str(proj), "--upgrade-preprints", "--only-kept", "--dry-run"])
            self.assertEqual(rc, 0)
            upg = json.loads(buf.getvalue())["preprint_upgrades"]
            self.assertEqual(upg["checked_preprints"], 1)
            self.assertEqual(upg["upgraded_count"], 1)
            self.assertTrue(upg["upgrades"][0]["outside_window"])
            self.assertFalse(any("Excluded+Preprint" in u for u in queried))

    def test_v311_pacm_journal_inference_and_corl_rss_ccf_full_names(self) -> None:
        from scripts import sync_derived
        from scripts.schema import match_ccf_conference_tier

        self.assertEqual(
            sync_derived.infer_venue_type("journal paper", "Proceedings of the ACM on Software Engineering"),
            "journal",
        )
        self.assertEqual(
            lit_search.infer_venue_type_from_doc_type("journal paper", "Proceedings of the ACM on Software Engineering"),
            "journal",
        )
        self.assertEqual(match_ccf_conference_tier("Conference on Robot Learning", "conference")[0], "CCF-B")
        self.assertEqual(match_ccf_conference_tier("Robotics: Science and Systems", "conference")[0], "CCF-B")


class AdaptiveFulltextAndDrilldownTests(unittest.TestCase):
    def _sample_long_arxiv_html(self) -> str:
        intro_text = "Intro background sentence. " * 140  # ~3,780 chars (> 1,800 low_value, < 4,000)
        method_text = "Method algorithm formulation detail. " * 200  # ~7,400 chars (< 12,000 high_value, > 4,000)
        ablation_text = "Ablation evaluation metric result 74.8% vs 53.2%. " * 300  # ~15,000 chars (> 12,000 high_value)
        misc_text = "Additional engineering notes and hardware appendix. " * 110  # ~5,720 chars (> 4,000 standard)
        return f"""<!doctype html>
        <html><body>
          <h1>Adaptive Dual-Tier Caching Test Paper</h1>
          <div class="ltx_abstract"><p>We evaluate our approach and reach 74.8% accuracy.</p></div>
          <h2>1 Introduction</h2>
          <p>{intro_text}</p>
          <h2>3 Proposed Method</h2>
          <p>{method_text}</p>
          <h3>4.3 Ablation Study</h3>
          <p>{ablation_text} TAIL_MARKER_4_3_LOSSLESS</p>
          <h2>5 Miscellaneous Notes</h2>
          <p>{misc_text} TAIL_MARKER_MISC</p>
          <figure class="ltx_table">
            <figcaption>Table 1: Main benchmark scores.</figcaption>
            <table>
              <tr><th>Method</th><th>Score</th><th>Latency</th></tr>
              <tr><td>Baseline</td><td>53.2</td><td>12.42</td></tr>
              <tr><td>Ours</td><td>74.8</td><td>2.70</td></tr>
            </table>
          </figure>
        </body></html>"""

    def test_role_adaptive_budgets_dual_tier_lossless_archive_and_uniform_opt_out(self) -> None:
        self.assertEqual(fetch_open_fulltext.classify_section_role("1 Introduction"), "low_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("2 Related Work"), "low_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("4.3 Ablation Study"), "high_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("5 Limitations and Discussion"), "high_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("6 Hardware Appendix"), "standard")

        with temporary_directory() as directory:
            proj = Path(directory) / "adaptive-ft"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "Adaptive Dual-Tier Caching Test Paper",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "ICML",
                        "arxiv_id": "2502.99999",
                        "final_decision": "keep",
                    }
                ],
            )
            html_bytes = self._sample_long_arxiv_html().encode("utf-8")

            def fake_bytes(url: str, **kwargs):
                if "arxiv.org/html/2502.99999" in url:
                    return 200, html_bytes, "text/html; charset=utf-8", None
                return 404, None, None, "not_found"

            buf = io.StringIO()
            with mock.patch.object(fetch_open_fulltext, "http_get_bytes", side_effect=fake_bytes), redirect_stdout(buf):
                rc = fetch_open_fulltext.main([str(proj)])
            self.assertEqual(rc, 0)
            manifest = json.loads(buf.getvalue())
            self.assertEqual(manifest["budget_mode"], "role_adaptive")
            self.assertEqual(manifest["summary"]["lossless_archives_written"], 1)

            card_text = (proj / "_fulltext_cache" / "R01.md").read_text(encoding="utf-8")
            full_text = (proj / "_fulltext_cache" / "R01.full.md").read_text(encoding="utf-8")

            # Lossless archive keeps every tail marker and zero truncation hints
            self.assertIn("TAIL_MARKER_4_3_LOSSLESS", full_text)
            self.assertIn("TAIL_MARKER_MISC", full_text)
            self.assertNotIn("[truncated", full_text)

            # Adaptive card: Method (~7.4k < 12k) is NOT truncated; Intro (~3.8k > 1.8k) and Ablation (~15k > 12k) ARE truncated with hints
            trunc_headings = {t["heading"] for t in manifest["records"][0]["truncated_sections"]}
            self.assertIn("1 Introduction", trunc_headings)
            self.assertNotIn("3 Proposed Method", trunc_headings)
            self.assertIn("4.3 Ablation Study", trunc_headings)
            self.assertIn("5 Miscellaneous Notes", trunc_headings)
            self.assertIn('--show-section "4.3"', card_text)
            self.assertIn("R01.full.md", card_text)

            # Uniform budget opt-out truncates Method (~7.4k > 4k)
            buf_uni = io.StringIO()
            with mock.patch.object(fetch_open_fulltext, "http_get_bytes", side_effect=fake_bytes), redirect_stdout(buf_uni):
                rc_uni = fetch_open_fulltext.main([str(proj), "--force", "--uniform-budget"])
            self.assertEqual(rc_uni, 0)
            uni_manifest = json.loads(buf_uni.getvalue())
            self.assertEqual(uni_manifest["budget_mode"], "uniform")
            uni_truncs = {t["heading"] for t in uni_manifest["records"][0]["truncated_sections"]}
            self.assertIn("3 Proposed Method", uni_truncs)

    def test_show_section_prints_lossless_section_from_full_archive_and_handles_miss(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "show-sec"
            create_fixture(proj)
            write_csv(
                proj,
                "screening.csv",
                [
                    {
                        **empty_row("screening.csv"),
                        "record_id": "R01",
                        "study_id": "S01",
                        "title": "Adaptive Dual-Tier Caching Test Paper",
                        "authors": "Alice Smith",
                        "year": "2025",
                        "venue": "ICML",
                        "arxiv_id": "2502.99999",
                        "final_decision": "keep",
                    }
                ],
            )
            html_bytes = self._sample_long_arxiv_html().encode("utf-8")

            def fake_bytes(url: str, **kwargs):
                if "arxiv.org/html/2502.99999" in url:
                    return 200, html_bytes, "text/html; charset=utf-8", None
                return 404, None, None, "not_found"

            # First fetch on demand via --show-section directly
            buf_hit = io.StringIO()
            with mock.patch.object(fetch_open_fulltext, "http_get_bytes", side_effect=fake_bytes), redirect_stdout(buf_hit):
                rc_hit = fetch_open_fulltext.main([str(proj), "--records", "R01", "--show-section", "4.3"])
            self.assertEqual(rc_hit, 0)
            out_hit = buf_hit.getvalue()
            self.assertIn("TAIL_MARKER_4_3_LOSSLESS", out_hit)
            self.assertNotIn("[truncated", out_hit)

            # Non-matching regex exits 1 and lists available headings
            buf_miss = io.StringIO()
            with redirect_stdout(buf_miss):
                rc_miss = fetch_open_fulltext.main([str(proj), "--records", "R01", "--show-section", "NonExistentXYZ"])
            self.assertEqual(rc_miss, 1)
            self.assertIn("Available headings:", buf_miss.getvalue())


class VerifyNumericGroundingTests(unittest.TestCase):
    def _build_cached_project(self, proj: Path) -> None:
        create_fixture(proj)
        cache_dir = proj / "_fulltext_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "R01.full.md").write_text(
            "\n".join(
                [
                    "# R01: Grounded Evaluation Paper",
                    "",
                    "- **source_mode**: `arxiv_html` | **source_used**: https://arxiv.org/html/2502.11111",
                    "",
                    "## Extracted Tables (1)",
                    "",
                    "### Table 1: Main benchmark results",
                    "",
                    "| Method | Accuracy | F1 | Latency (s) | Corpus |",
                    "| --- | --- | --- | --- | --- |",
                    "| Baseline | 53.2 | 0.7379 | 12.42 | 66,581 |",
                    "| Ours | 74.8 | 0.9200 | 2.70 | 66,581 |",
                    "",
                    "## Full Section Text",
                    "",
                    "### 4.2 Results",
                    "",
                    "Our method achieves 98.5% on LIBERO and 27.31% on hard OOD splits.",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    def test_four_tier_grounding_and_noise_filtering_zero_false_positives(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "grounding-ok"
            self._build_cached_project(proj)
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {
                        **empty_row("evidence_table.csv"),
                        "record_id": "R01",
                        "ref_no": "[1]",
                        "cite_key": "smith2025",
                        "technical_route": "route-a",
                        "outcomes": "Recall@5, F1, Latency (s)",
                        "key_findings": (
                            "In 2025 on 2WikiMultiHopQA with Qwen2.5-7B and π0.5 (Table 1, Sec. 4.2, top-20, 3跳, 5条路线), "
                            "Ours reaches 74.8% (+21.6pt over Baseline 53.2%), 92% F1 (vs 73.8% rounded from 0.7379), "
                            "4.6x speedup (12.42s -> 2.70s) across 6.7万 blocks, and 98.5% on LIBERO."
                        ),
                        "citable_claim": "Ours improves accuracy by +21.6pt to 74.8% with 4.6x lower latency [1].",
                        "evidence_strength": "strong",
                        "evidence_locator": "Sec. 4.2, Table 1",
                        "methodological_quality": "high",
                    }
                ],
            )
            write_csv(
                proj,
                "claim_registry.csv",
                [
                    {
                        **empty_row("claim_registry.csv"),
                        "claim_id": "C01",
                        "claim_type": "comparison",
                        "claim": "Ours reaches 74.8% and 98.5% (+21.6pt gain, 92% F1) over Baseline [1].",
                        "supporting_refs": "[1]",
                        "confidence": "high",
                        "partial_dependency": "none",
                        "sensitivity_without_partial": "No partial dependence.",
                        "evidence_locators": "[1] Table 1",
                        "draft_section": "4",
                    }
                ],
            )
            (proj / "review_draft.md").write_text(
                "# Review\n\n## 2. 检索与筛选方法\n\n共纳入 39 篇候选与 15 篇核心文献（覆盖率 100%）。\n\n"
                "## 4. 实证结果\n\n在 6.7万 块语料上，Ours 在 Table 1 中达到 74.8% 与 92% F1，耗时 2.70s（较 12.42s 提速 4.6倍），在困难子集为 27.31% [1]。\n",
                encoding="utf-8",
            )

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = verify_numeric_grounding.main([str(proj), "--fail-on-ungrounded"])
            self.assertEqual(rc, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["summary"]["ungrounded"], 0)
            tiers = report["summary"]["grounded_by_tier"]
            self.assertGreater(tiers["exact"], 0)
            self.assertGreater(tiers["scaled_percent"], 0)
            self.assertGreater(tiers["derived_delta_or_ratio"], 0)
            meta = json.loads((proj / "metadata.json").read_text(encoding="utf-8"))
            self.assertIn("verify_numeric_grounding.py", meta["ai_assistance_disclosure"]["verification_tools_run"])

    def test_catches_five_injected_micro_hallucinations_and_links_review_lint_warning(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "grounding-redteam"
            self._build_cached_project(proj)
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {
                        **empty_row("evidence_table.csv"),
                        "record_id": "R01",
                        "ref_no": "[1]",
                        "cite_key": "smith2025",
                        "technical_route": "route-a",
                        "datasets": "LIBERO",
                        "method": "Dual-tier cached retrieval",
                        "comparators": "Baseline",
                        "outcomes": "Accuracy, Latency",
                        "key_findings": "Ours reaches 74.1% accuracy with +33.7pt gain and latency 18.42s.",
                        "limitations": "Single benchmark.",
                        "review_relevance": "Core study",
                        "evidence_strength": "strong",
                        "evidence_direction": "supportive",
                        "evidence_checked": "Full text checked.",
                        "evidence_locator": "Sec. 4.2, Table 1",
                        "methodological_quality": "high",
                        "comparison_validity": "comparable",
                        "citable_claim": "Micro-hallucination test row.",
                    }
                ],
            )
            write_csv(
                proj,
                "claim_registry.csv",
                [
                    {
                        **empty_row("claim_registry.csv"),
                        "claim_id": "C01",
                        "claim_type": "comparison",
                        "claim": "Ours reaches 95.8% on LIBERO [1].",
                        "supporting_refs": "[1]",
                        "boundary_conditions": "LIBERO only",
                        "confidence": "high",
                        "partial_dependency": "none",
                        "sensitivity_without_partial": "Unchanged without partial.",
                        "evidence_locators": "[1] Sec. 4.2",
                        "draft_section": "4",
                    }
                ],
            )
            (proj / "review_draft.md").write_text(
                "# Review\n\n## 2.1 AI Assistance Disclosure\n\nThis targeted evidence review used AI assistance; human_verification_status is pending.\n\n"
                "## 4. Results\n\nOn hard splits, Ours achieves 29.31% accuracy [1].\n\n## References\n\n[1] Smith (2025).\n",
                encoding="utf-8",
            )

            # Default mode returns exit 0 with status='warning'
            buf_def = io.StringIO()
            with redirect_stdout(buf_def):
                rc_def = verify_numeric_grounding.main([str(proj)])
            self.assertEqual(rc_def, 0)
            rep = json.loads(buf_def.getvalue())
            self.assertEqual(rep["status"], "warning")
            caught_tokens = {f["raw_token"] for f in rep["ungrounded_findings"]}
            for expected_tok in ("74.1%", "+33.7pt", "18.42s", "95.8%", "29.31%"):
                self.assertIn(expected_tok, caught_tokens)

            # --fail-on-ungrounded returns exit 1
            with redirect_stdout(io.StringIO()):
                rc_fail = verify_numeric_grounding.main([str(proj), "--fail-on-ungrounded"])
            self.assertEqual(rc_fail, 1)

            # review_lint.py surfaces numeric_grounding_report.json as a warning (not error)
            lint_res = subprocess.run(
                [sys.executable, str(PACKAGE_ROOT / "scripts" / "review_lint.py"), str(proj)],
                cwd=PACKAGE_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            lint_rep = json.loads(lint_res.stdout)
            num_issues = [i for i in lint_rep["issues"] if i["file"] == "numeric_grounding_report.json"]
            self.assertEqual(len(num_issues), 1)
            self.assertEqual(num_issues[0]["severity"], "warning")
            self.assertIn("5 ungrounded number(s)", num_issues[0]["message"])

    def test_skips_uncached_and_unavailable_cards_without_false_alarms(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "grounding-skip"
            create_fixture(proj)
            cache_dir = proj / "_fulltext_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / "R01.md").write_text(
                "# R01: Unavailable Paywalled Paper\n\n- **source_mode**: `unavailable` | **source_used**: none\n",
                encoding="utf-8",
            )
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {
                        **empty_row("evidence_table.csv"),
                        "record_id": "R01",
                        "ref_no": "[1]",
                        "key_findings": "Abstract notes 88.4% precision on private dataset.",
                        "evidence_strength": "partial",
                    }
                ],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = verify_numeric_grounding.main([str(proj), "--fail-on-ungrounded"])
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            self.assertEqual(rep["summary"]["records_skipped_no_cache"], 1)
            self.assertEqual(rep["summary"]["ungrounded"], 0)


class PlanExtractBatchesTests(unittest.TestCase):
    def _make_ten_paper_project(self, proj: Path) -> None:
        create_fixture(proj, include_evidence=False, include_reference_map=False)
        sc_rows = []
        for idx in range(1, 11):
            rid = f"R{idx:02d}"
            sc_rows.append(
                {
                    **empty_row("screening.csv"),
                    "record_id": rid,
                    "study_id": f"S{idx:02d}",
                    "title": f"Empirical Study {idx} on Graph Retrieval",
                    "authors": f"Author {idx}",
                    "year": str(2024 + (idx % 3)),
                    "venue": "ICML" if idx % 2 == 0 else "arXiv",
                    "document_type": "conference paper" if idx % 2 == 0 else "preprint",
                    "full_text_status": "full_text",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "final_decision": "keep",
                }
            )
        write_csv(proj, "screening.csv", sc_rows)
        cache_dir = proj / "_fulltext_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        # Put a truncated section marker in R01.md
        (cache_dir / "R01.md").write_text(
            '# R01: Study 1\n\n## Section Excerpts\n\n### 4.3 Ablation Study\n\n'
            'Short text ... [truncated 2,500 chars -> run: fetch_open_fulltext.py "proj" --records R01 --show-section "4.3" or read _fulltext_cache/R01.full.md]\n',
            encoding="utf-8",
        )

    def test_plan_stratification_backend_agnostic_descriptor_and_unextracted_only(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "batch-plan"
            self._make_ten_paper_project(proj)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = plan_extract_batches.main(
                    [str(proj), "--plan", "--batch-size", "4", "--routes", "ppr-memory-graph,community-graph"]
                )
            self.assertEqual(rc, 0)
            plan = json.loads(buf.getvalue())
            self.assertEqual(plan["runner_contract"], "evidence-lit-review-map-reduce-v1")
            self.assertEqual(plan["total_targeted"], 10)
            self.assertEqual(plan["batch_count"], 3)
            self.assertEqual(plan["locked_routes"], ["ppr-memory-graph", "community-graph"])

            # Verify every batch descriptor exposes backend-agnostic API runner fields
            all_assigned: list[str] = []
            for b in plan["batches"]:
                for key in ("batch_id", "record_ids", "brief_path", "input_cards", "output_json", "required_columns", "enum_constraints"):
                    self.assertIn(key, b)
                self.assertTrue(Path(b["brief_path"]).is_file())
                all_assigned.extend(b["record_ids"])
            self.assertEqual(len(set(all_assigned)), 10)

            # R01 brief includes the truncated-section drill-down hint
            r01_brief = next(Path(b["brief_path"]).read_text(encoding="utf-8") for b in plan["batches"] if "R01" in b["record_ids"])
            self.assertIn('--show-section "4.3"', r01_brief)

            # Pre-populate 6 rows in evidence_table.csv and verify --unextracted-only plans only the remaining 4
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {
                        **empty_row("evidence_table.csv"),
                        "record_id": f"R{i:02d}",
                        "method": f"Method {i}",
                        "key_findings": f"Finding {i}",
                    }
                    for i in range(1, 7)
                ],
            )
            buf_inc = io.StringIO()
            with redirect_stdout(buf_inc):
                rc_inc = plan_extract_batches.main([str(proj), "--plan", "--batch-size", "4", "--unextracted-only"])
            self.assertEqual(rc_inc, 0)
            plan_inc = json.loads(buf_inc.getvalue())
            self.assertEqual(plan_inc["total_targeted"], 4)
            self.assertEqual(plan_inc["batch_count"], 1)

    def test_merge_upserts_and_triggers_all_five_cross_batch_drift_checks(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "batch-merge-drift"
            self._make_ten_paper_project(proj)

            with redirect_stdout(io.StringIO()):
                plan_extract_batches.main(
                    [str(proj), "--plan", "--batch-size", "4", "--routes", "ppr-memory-graph,community-graph"]
                )
            plan = json.loads((proj / "_batches" / "batch_plan.json").read_text(encoding="utf-8"))

            # Ensure R01 (which has a truncated Sec. 4.3 marker) is placed in b1's card path or write truncated card for b1[0]
            b1 = plan["batches"][0]
            trunc_rid = b1["record_ids"][0]
            (proj / "_fulltext_cache" / f"{trunc_rid}.md").write_text(
                f'# {trunc_rid}: Study\n\n## Section Excerpts\n\n### 4.3 Ablation Study\n\n'
                f'Short text ... [truncated 2,500 chars -> run: fetch_open_fulltext.py "proj" --records {trunc_rid} --show-section "4.3" or read _fulltext_cache/{trunc_rid}.full.md]\n',
                encoding="utf-8",
            )
            b1_rows = []
            for rid in b1["record_ids"]:
                b1_rows.append(
                    {
                        "record_id": rid,
                        "technical_route": "ppr-memory-graph",
                        "method": "Detailed graph indexing architecture with multi-hop propagation and calibrated reranking. " * 4,
                        "key_findings": "Achieves 74.8% recall and 48.6% F1 on MuSiQue under controlled 1000-question protocol. " * 4,
                        "limitations": "Offline extraction cost scales linearly with corpus passages and depends on strong LLM. " * 3,
                        "evidence_strength": "strong",
                        "evidence_locator": "Sec. 4.3, Table 2" if rid == trunc_rid else "Sec. 4.1, Table 1",
                        "methodological_quality": "high",
                    }
                )
            Path(b1["output_json"]).write_text(json.dumps(b1_rows, indent=2), encoding="utf-8")

            # Batch 2: all moderate (0% high -> triggers quality skew), near-duplicate unregistered route ("ppr-memory-graphs"),
            # and very short fatigued prose (<50% of median depth), plus omit batch 3 (triggers missing extraction)
            b2 = plan["batches"][1]
            b2_rows = []
            for rid in b2["record_ids"]:
                b2_rows.append(
                    {
                        "record_id": rid,
                        "technical_route": "ppr-memory-graphs",
                        "method": "Short method.",
                        "key_findings": "Short result.",
                        "limitations": "Short limit.",
                        "evidence_strength": "strong",
                        "evidence_locator": "Sec. 3.1",
                        "methodological_quality": "moderate",
                    }
                )
            Path(b2["output_json"]).write_text(json.dumps(b2_rows, indent=2), encoding="utf-8")

            # Dry-run merge validates without mutating evidence_table.csv
            buf_dry = io.StringIO()
            with redirect_stdout(buf_dry):
                rc_dry = plan_extract_batches.main([str(proj), "--merge", "--strict-enums", "--dry-run"])
            self.assertEqual(rc_dry, 0, buf_dry.getvalue())
            with (proj / "evidence_table.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 0)

            # Live merge upserts rows and triggers all 5 drift checks
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = plan_extract_batches.main([str(proj), "--merge", "--strict-enums"])
            self.assertEqual(rc, 0, buf.getvalue())
            res = json.loads(buf.getvalue())
            self.assertEqual(res["upsert_summary"]["inserted"], len(b1_rows) + len(b2_rows))

            checks_triggered = {w["check"] for w in res["drift_audit"]["warnings"]}
            self.assertIn("missing_extractions", checks_triggered)
            self.assertIn("route_vocabulary_drift", checks_triggered)
            self.assertIn("route_near_duplicates", checks_triggered)
            self.assertIn("quality_rating_skew", checks_triggered)
            self.assertIn("extraction_fatigue", checks_triggered)
            self.assertIn("truncated_section_citations", checks_triggered)

    def test_audit_only_synthesizes_virtual_batches_on_clean_project(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "audit-only"
            create_fixture(proj)
            write_csv(
                proj,
                "evidence_table.csv",
                [
                    {
                        **empty_row("evidence_table.csv"),
                        "record_id": "R01",
                        "ref_no": "[1]",
                        "technical_route": "route-a",
                        "method": "Structured retrieval pipeline with verified anchors.",
                        "key_findings": "Reaches 74.8% recall on benchmark.",
                        "limitations": "Single benchmark.",
                        "evidence_strength": "strong",
                        "evidence_locator": "Sec. 4.1",
                        "methodological_quality": "high",
                    }
                ],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = plan_extract_batches.main([str(proj), "--audit-only"])
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            self.assertEqual(rep["status"], "pass")
            self.assertTrue((proj / "_batches" / "batch_drift_report.json").is_file())

    def test_merge_fails_cleanly_when_no_batch_json_files_exist(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "merge-empty"
            self._make_ten_paper_project(proj)
            with redirect_stdout(io.StringIO()):
                plan_extract_batches.main([str(proj), "--plan"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = plan_extract_batches.main([str(proj), "--merge"])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(buf.getvalue())["status"], "error")


class AtomicIOTests(unittest.TestCase):
    def test_csv_keeps_utf8_bom_while_json_and_md_are_bom_free_and_journaled(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "atomic-bom"
            proj.mkdir(parents=True, exist_ok=True)
            csv_path = proj / "sample.csv"
            json_path = proj / "sample.json"
            md_path = proj / "sample.md"

            csv_sha = atomic_io.atomic_write_csv(
                csv_path,
                ["record_id", "title"],
                [{"record_id": "R01", "title": "中文综述标题"}],
                project_dir=proj,
                caller="unit_test",
            )
            json_sha = atomic_io.atomic_write_json(
                json_path, {"topic": "中文"}, project_dir=proj, caller="unit_test"
            )
            md_sha = atomic_io.atomic_write_text(
                md_path, "# 中文标题\n", project_dir=proj, caller="unit_test"
            )

            self.assertTrue(csv_path.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertFalse(json_path.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertFalse(md_path.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertEqual(atomic_io.sha256_file(csv_path), csv_sha)
            self.assertEqual(atomic_io.sha256_file(json_path), json_sha)
            self.assertEqual(atomic_io.sha256_file(md_path), md_sha)

            journal_lines = (proj / ".evidence_state" / "journal.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(journal_lines), 3)
            entries = [json.loads(line) for line in journal_lines]
            self.assertEqual([e["file"] for e in entries], ["sample.csv", "sample.json", "sample.md"])
            self.assertEqual(entries[0]["sha256"], csv_sha)

    def test_transient_permission_error_retries_and_persistent_lock_cleans_tmp(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "atomic-retry"
            proj.mkdir(parents=True, exist_ok=True)
            target = proj / "locked.json"

            real_replace = atomic_io.os.replace
            calls = {"n": 0}

            def flaky_replace(src: object, dst: object) -> None:
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError(13, "File locked by Excel")
                real_replace(src, dst)

            with mock.patch.object(atomic_io.os, "replace", side_effect=flaky_replace):
                digest = atomic_io.atomic_write_bytes(
                    target, b'{"ok": true}\n', max_replace_retries=5, retry_base_sec=0.001
                )
            self.assertEqual(calls["n"], 3)
            self.assertEqual(atomic_io.sha256_file(target), digest)
            self.assertEqual(list(proj.glob("*.tmp")), [])

            with mock.patch.object(atomic_io.os, "replace", side_effect=PermissionError(13, "Always locked")):
                with self.assertRaises(PermissionError) as ctx:
                    atomic_io.atomic_write_bytes(
                        target, b'{"fail": true}\n', max_replace_retries=2, retry_base_sec=0.001
                    )
            self.assertIn("Close Excel/WPS", str(ctx.exception))
            self.assertEqual(list(proj.glob("*.tmp")), [])

    def test_gb18030_cnki_bibtex_import_succeeds(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "cnki-gb18030"
            create_fixture(proj, include_evidence=False, include_reference_map=False)
            write_csv(proj, "screening.csv", [])

            bib_text = (
                "@article{Zhang2025Graph,\n"
                "  title = {面向多跳推理的知识图谱增强检索方法研究},\n"
                "  author = {张三 and 李四},\n"
                "  journal = {计算机学报},\n"
                "  year = {2025},\n"
                "  doi = {10.11897/SP.J.1016.2025.00123}\n"
                "}\n"
            )
            gb_bib = proj / "cnki_export.bib"
            gb_bib.write_bytes(bib_text.encode("gb18030"))

            decoded = atomic_io.read_text_with_fallback(gb_bib)
            self.assertIn("面向多跳推理的知识图谱增强检索方法研究", decoded)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = sync_derived.main([str(proj), "--import-bib", str(gb_bib)])
            self.assertEqual(rc, 0, buf.getvalue())
            rows = atomic_io.read_csv_rows(proj / "screening.csv")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["title"], "面向多跳推理的知识图谱增强检索方法研究")
            self.assertEqual(rows[0]["venue"], "计算机学报")


class ChineseCitationAndCNKITests(unittest.TestCase):
    def test_cjk_normalization_and_surname_extraction(self) -> None:
        title = "面向多跳推理的图增强检索生成（GraphRAG）研究进展"
        self.assertEqual(verify_citations.title_similarity(title, title), 1.0)
        self.assertIn("面向多跳推理", verify_citations.normalize_text(title))
        self.assertEqual(verify_citations.first_author_surname("张三; 李四"), "张三")
        self.assertEqual(verify_citations.first_author_surname("王小明、赵大伟"), "王小明")
        self.assertEqual(verify_citations.first_author_surname("Albert Einstein; Niels Bohr"), "einstein")

    def test_cnki_doi_falls_back_to_doi_org_html_meta_and_handle_only_warns_in_lint(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "cnki-fallback"
            create_fixture(
                proj,
                draft=(
                    "# 综述\n\n测试正文 [1] 与 [2]。\n\n"
                    "## AI Assistance Disclosure\n"
                    "Assisted under Cochrane RAISE 2026 and PRISMA-AI; human verification completed.\n"
                ),
            )
            sc1 = empty_row("screening.csv")
            sc1.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "基于知识图谱的多跳问答检索方法",
                    "authors": "张三; 李四",
                    "year": "2025",
                    "venue": "计算机学报",
                    "document_type": "journal paper",
                    "doi": "10.11897/SP.J.1016.2025.00101",
                    "candidate_source": "CNKI",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                }
            )
            sc2 = empty_row("screening.csv")
            sc2.update(
                {
                    "record_id": "R02",
                    "study_id": "S02",
                    "title": "复杂约束下的中文文献验证机制",
                    "authors": "王五; 赵六",
                    "year": "2025",
                    "venue": "软件学报",
                    "document_type": "journal paper",
                    "doi": "10.13328/j.cnki.jos.007123",
                    "candidate_source": "CNKI",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                }
            )
            write_csv(proj, "screening.csv", [sc1, sc2])

            ev1 = empty_row("evidence_table.csv")
            ev1.update(
                {
                    "record_id": "R01",
                    "ref_no": "[1]",
                    "cite_key": "Zhang2025",
                    "technical_route": "graph-rag",
                    "evidence_strength": "strong",
                    "evidence_checked": "Checked local Chinese PDF.",
                    "evidence_locator": "第 3 节, 表 1",
                    "methodological_quality": "high",
                }
            )
            ev2 = empty_row("evidence_table.csv")
            ev2.update(
                {
                    "record_id": "R02",
                    "ref_no": "[2]",
                    "cite_key": "Wang2025",
                    "technical_route": "graph-rag",
                    "evidence_strength": "strong",
                    "evidence_checked": "Checked local Chinese PDF.",
                    "evidence_locator": "第 4 节, 表 2",
                    "methodological_quality": "moderate",
                }
            )
            write_csv(proj, "evidence_table.csv", [ev1, ev2])

            def fake_http(url: str, *, headers: dict, timeout: float = 15.0, **kwargs: object):
                if "api.openalex.org" in url:
                    return 200, json.dumps({"results": []}), None
                if "api.crossref.org" in url:
                    return 404, "", "not_found"
                if "doi.org/api/handles/10.13328" in url:
                    return 200, json.dumps({"responseCode": 1, "values": [{"type": "URL", "data": {"value": "https://kns.cnki.net/kcms/detail/1"}}]}), None
                if "doi.org/10.11897" in url:
                    if "csl+json" in (headers.get("Accept") or ""):
                        return 406, "", "HTTP 406"
                    html_doc = (
                        '<html><head>'
                        '<meta name="citation_title" content="基于知识图谱的多跳问答检索方法">'
                        '<meta name="citation_author" content="张三">'
                        '<meta name="citation_publication_date" content="2025-05-01">'
                        '</head><body></body></html>'
                    )
                    return 200, html_doc, None
                if "doi.org/10.13328" in url:
                    return 403, "<html><title>Access Denied</title></html>", "HTTP 403"
                return 404, "", "not_found"

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = verify_citations.main([str(proj)])
            self.assertEqual(rc, 0, buf.getvalue())
            report = json.loads((proj / "citation_verification_report.json").read_text(encoding="utf-8"))
            by_id = {r["record_id"]: r for r in report["records"]}
            self.assertEqual(by_id["R01"]["status"], "verified")
            self.assertEqual(by_id["R01"]["source"], "doi.org Landing")
            self.assertEqual(by_id["R02"]["status"], "handle_resolved_title_unverified")

            # Verify review_lint surfaces handle_resolved_title_unverified as warning (not hard error)
            with redirect_stdout(io.StringIO()):
                sync_derived.main([str(proj)])
            lint_out = proj / "lint_check.json"
            with redirect_stdout(io.StringIO()):
                review_lint.main([str(proj), "--output", str(lint_out)])
            lint_rep = json.loads(lint_out.read_text(encoding="utf-8"))
            lint_warnings = [i["message"] for i in lint_rep["issues"] if i["severity"] == "warning"]
            lint_errors = [i["message"] for i in lint_rep["issues"] if i["severity"] == "error"]
            self.assertTrue(
                any("handle-resolved" in w and "R02" in w for w in lint_warnings),
                lint_warnings,
            )
            self.assertFalse(
                any("handle-resolved" in e for e in lint_errors),
                lint_errors,
            )

    def test_cstr_zero_column_extraction_and_verification(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "cstr-check"
            create_fixture(proj)
            sc = empty_row("screening.csv")
            sc.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "中国科学数据开放基准集",
                    "authors": "陈七",
                    "year": "2025",
                    "venue": "中国科学数据",
                    "document_type": "dataset",
                    "doi": "CSTR:31253.11.sciencedb.00001",
                    "source_url": "https://www.cstr.cn/31253.11.sciencedb.00001",
                    "candidate_source": "CSTR",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                }
            )
            write_csv(proj, "screening.csv", [sc])

            def fake_http(url: str, *, headers: dict, timeout: float = 15.0, **kwargs: object):
                if "cstr.cn" in url:
                    html_doc = (
                        '<html><head>'
                        '<meta name="citation_title" content="中国科学数据开放基准集">'
                        '<meta name="citation_author" content="陈七">'
                        '<meta name="citation_date" content="2025-06-01">'
                        '</head><body></body></html>'
                    )
                    return 200, html_doc, None
                return 404, "", "not_found"

            with mock.patch.object(verify_citations, "http_get_text", side_effect=fake_http):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = verify_citations.main([str(proj)])
            self.assertEqual(rc, 0, buf.getvalue())
            report = json.loads((proj / "citation_verification_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["records"][0]["status"], "verified")
            self.assertEqual(report["records"][0]["source"], "CSTR")


class GBT7714AndLocalChinesePDFTests(unittest.TestCase):
    def test_gbt7714_2025_vs_2015_formatting_rules(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "gbt-styles"
            create_fixture(
                proj,
                draft="# 中文综述草稿\n\n如 [1]、[2] 与 [3] 所示。\n",
            )
            rows_sc = [
                {
                    **empty_row("screening.csv"),
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Relativity and Graph Reasoning",
                    "authors": "Albert Einstein; Niels Bohr",
                    "year": "2025",
                    "venue": "arXiv",
                    "document_type": "preprint",
                    "arxiv_id": "2501.00001",
                    "source_url": "https://arxiv.org/abs/2501.00001",
                    "candidate_source": "arXiv",
                    "retrieval_date": "2026-07-05",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R02",
                    "study_id": "S02",
                    "title": "多跳检索结构化方法",
                    "authors": "张三; 李四",
                    "year": "2025",
                    "venue": "清华大学",
                    "document_type": "thesis",
                    "candidate_source": "CNKI",
                    "retrieval_date": "2026-07-05",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R03",
                    "study_id": "S03",
                    "title": "科学证据公开基准数据集",
                    "authors": "王五",
                    "year": "2025",
                    "venue": "中国科学数据",
                    "document_type": "dataset",
                    "doi": "CSTR:31253.11.sciencedb.00099",
                    "source_url": "https://www.cstr.cn/31253.11.sciencedb.00099",
                    "candidate_source": "CSTR",
                    "retrieval_date": "2026-07-05",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                },
            ]
            write_csv(proj, "screening.csv", rows_sc)
            rows_ev = [
                {
                    **empty_row("evidence_table.csv"),
                    "record_id": f"R0{i}",
                    "ref_no": f"[{i}]",
                    "cite_key": f"Key2025_{i}",
                    "technical_route": "route-a",
                    "evidence_strength": "strong",
                    "evidence_checked": "Checked.",
                    "evidence_locator": "Sec. 3",
                    "methodological_quality": "high",
                }
                for i in (1, 2, 3)
            ]
            write_csv(proj, "evidence_table.csv", rows_ev)

            # 2025 mode (and auto for Chinese draft)
            with redirect_stdout(io.StringIO()):
                rc_2025 = sync_derived.main([str(proj), "--bib-style", "auto"])
            self.assertEqual(rc_2025, 0)
            draft_2025 = (proj / "review_draft.md").read_text(encoding="utf-8")
            self.assertIn("Einstein A, Bohr N.", draft_2025)
            self.assertNotIn("EINSTEIN A", draft_2025)
            self.assertIn("[PP/OL]", draft_2025)
            self.assertIn("[2026-07-05]", draft_2025)
            self.assertIn("张三, 李四. 多跳检索结构化方法[D]. 清华大学, 2025.", draft_2025)
            # Print thesis line must NOT contain online access date
            thesis_line = [ln for ln in draft_2025.splitlines() if "[2]" in ln][0]
            self.assertNotIn("[2026-07-05]", thesis_line)
            self.assertIn("[DS/OL]", draft_2025)
            self.assertIn("CSTR:31253.11.sciencedb.00099", draft_2025)

            # 2015 legacy mode uses ALL-CAPS Western surnames
            with redirect_stdout(io.StringIO()):
                rc_2015 = sync_derived.main([str(proj), "--bib-style", "gbt7714-2015"])
            self.assertEqual(rc_2015, 0)
            draft_2015 = (proj / "review_draft.md").read_text(encoding="utf-8")
            self.assertIn("EINSTEIN A, BOHR N.", draft_2015)

    def test_chinese_pdf_headings_and_missing_fulltext_manifest(self) -> None:
        self.assertIsNotNone(fetch_open_fulltext.PDF_HEADING_RE.match("1 引言"))
        self.assertIsNotNone(fetch_open_fulltext.PDF_HEADING_RE.match("3.2 消融实验与误差分析"))
        self.assertIsNotNone(fetch_open_fulltext.PDF_HEADING_RE.match("一、相关工作"))
        self.assertIsNotNone(fetch_open_fulltext.PDF_HEADING_RE.match("第一章 绪论"))
        self.assertEqual(fetch_open_fulltext.classify_section_role("1 引言与研究背景"), "low_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("3 研究方法与消融实验"), "high_value")
        self.assertEqual(fetch_open_fulltext.TABLE_MENTION_RE.findall("详见表 1 和表 2.1 结果"), ["1", "2.1"])
        self.assertEqual(fetch_open_fulltext.FIG_MENTION_RE.findall("如图 3 所示"), ["3"])

        with temporary_directory() as directory:
            proj = Path(directory) / "byop-manifest"
            create_fixture(proj, evidence_strength="partial")
            sc = empty_row("screening.csv")
            sc.update(
                {
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Paywalled Chinese Study",
                    "authors": "张三",
                    "year": "2025",
                    "venue": "计算机学报",
                    "document_type": "journal paper",
                    "doi": "10.11897/SP.J.1016.2025.99999",
                    "candidate_source": "CNKI",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "abstract_only",
                    "final_decision": "keep",
                }
            )
            write_csv(proj, "screening.csv", [sc])

            mocked_abstract = (
                {"sections": [{"heading": "Abstract", "text": "Only abstract."}], "tables": [], "figures": []},
                "Crossref",
                None,
            )
            with mock.patch.object(fetch_open_fulltext, "fetch_doi_abstract_fallback", return_value=mocked_abstract):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = fetch_open_fulltext.main([str(proj)])
            self.assertEqual(rc, 0, buf.getvalue())
            manifest = proj / "missing_fulltext_manifest.csv"
            self.assertTrue(manifest.is_file())
            m_rows = atomic_io.read_csv_rows(manifest)
            self.assertEqual(len(m_rows), 1)
            self.assertEqual(m_rows[0]["record_id"], "R01")
            self.assertEqual(m_rows[0]["suggested_pdf_filename"], "R01.pdf")


class ComplianceAndBlindAuditTests(unittest.TestCase):
    def test_prisma_ai_no_false_positive_while_prisma_2020_still_errors(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "prisma-ai-ok"
            create_fixture(
                proj,
                draft=(
                    "# Targeted Review\n\n"
                    "Evidence synthesis [1].\n\n"
                    "## AI Assistance Disclosure\n"
                    "Following Cochrane RAISE 2026 and PRISMA-AI guidance, all outputs were verified by human authors.\n"
                ),
            )
            with redirect_stdout(io.StringIO()):
                sync_derived.main([str(proj)])
            out_ok = proj / "lint_ok.json"
            with redirect_stdout(io.StringIO()):
                review_lint.main([str(proj), "--output", str(out_ok)])
            rep_ok = json.loads(out_ok.read_text(encoding="utf-8"))
            ok_errors = [i["message"] for i in rep_ok["issues"] if i["severity"] == "error"]
            ok_warnings = [i["message"] for i in rep_ok["issues"] if i["severity"] == "warning"]
            self.assertFalse(any("systematic review" in e.lower() for e in ok_errors), ok_errors)
            self.assertFalse(any("AI assistance disclosure" in w for w in ok_warnings), ok_warnings)

            # Unnegated PRISMA 2020 claim must still error
            (proj / "review_draft.md").write_text(
                "# Targeted Review\n\nThis study follows PRISMA 2020 systematic review guidelines [1].\n",
                encoding="utf-8",
            )
            out_bad = proj / "lint_bad.json"
            with redirect_stdout(io.StringIO()):
                rc_bad = review_lint.main([str(proj), "--output", str(out_bad)])
            self.assertEqual(rc_bad, 1)
            rep_bad = json.loads(out_bad.read_text(encoding="utf-8"))
            bad_errors = [i["message"] for i in rep_bad["issues"] if i["severity"] == "error"]
            self.assertTrue(any("systematic review" in e.lower() for e in bad_errors), bad_errors)

    def test_blind_audit_is_readonly_and_catches_tampered_citation_report(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "blind-audit"
            create_fixture(
                proj,
                draft=(
                    "# Targeted Review\n\n"
                    "Core claim supported by [1].\n\n"
                    "## AI Assistance Disclosure\n"
                    "Following Cochrane RAISE 2026 and PRISMA-AI, all evidence tables were verified by humans.\n"
                ),
            )
            with redirect_stdout(io.StringIO()):
                sync_derived.main([str(proj)])
            meta_before = (proj / "metadata.json").read_bytes()

            out_report = Path(directory) / "blind_report.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                review_lint.main([str(proj), "--blind-audit", "--output", str(out_report)])
            meta_after = (proj / "metadata.json").read_bytes()
            self.assertEqual(meta_before, meta_after, "--blind-audit must not mutate metadata.json")

            rep = json.loads(out_report.read_text(encoding="utf-8"))
            self.assertEqual(rep["audit_mode"], "blind_audit")
            self.assertIn("artifact_hashes", rep)
            self.assertIn("screening.csv", rep["artifact_hashes"])
            self.assertIsInstance(rep["blind_audit_findings"], list)

            # Inject a failing citation_verification_report.json -> strict blind audit must exit 1
            atomic_io.atomic_write_json(
                proj / "citation_verification_report.json",
                {
                    "records": [
                        {
                            "record_id": "R01",
                            "status": "not_found",
                            "claimed_title": "Fixture study",
                        }
                    ]
                },
            )
            out_fail = Path(directory) / "blind_fail.json"
            with redirect_stdout(io.StringIO()):
                rc_fail = review_lint.main([str(proj), "--blind-audit", "--strict", "--output", str(out_fail)])
            self.assertEqual(rc_fail, 1)
            rep_fail = json.loads(out_fail.read_text(encoding="utf-8"))
            self.assertTrue(len(rep_fail["blind_audit_findings"]) >= 1)


class CoCitationSentinelAndStatusTests(unittest.TestCase):
    def test_co_citation_expansion_and_sentinel_recall_gate(self) -> None:
        with temporary_directory() as directory:
            proj = Path(directory) / "cocite-sentinel"
            create_fixture(proj)
            rows = [
                {
                    **empty_row("screening.csv"),
                    "record_id": "R01",
                    "study_id": "S01",
                    "title": "Seed Paper One",
                    "authors": "Alice Smith",
                    "year": "2025",
                    "venue": "ICML",
                    "document_type": "conference paper",
                    "doi": "10.1000/seed.1",
                    "candidate_source": "OpenAlex",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                },
                {
                    **empty_row("screening.csv"),
                    "record_id": "R02",
                    "study_id": "S02",
                    "title": "Seed Paper Two",
                    "authors": "Bob Jones",
                    "year": "2025",
                    "venue": "NeurIPS",
                    "document_type": "conference paper",
                    "doi": "10.1000/seed.2",
                    "candidate_source": "OpenAlex",
                    "retrieval_date": "2026-01-01",
                    "version_relation": "independent",
                    "pass_a_decision": "keep",
                    "pass_b_decision": "keep",
                    "full_text_status": "full_text",
                    "final_decision": "keep",
                },
            ]
            write_csv(proj, "screening.csv", rows)

            oa_seed_1 = {
                "id": "https://openalex.org/W1",
                "doi": "https://doi.org/10.1000/seed.1",
                "display_name": "Seed Paper One",
                "referenced_works": ["https://openalex.org/W999", "https://openalex.org/W888"],
            }
            oa_seed_2 = {
                "id": "https://openalex.org/W2",
                "doi": "https://doi.org/10.1000/seed.2",
                "display_name": "Seed Paper Two",
                "referenced_works": ["https://openalex.org/W999"],
            }
            oa_foundational = {
                "id": "https://openalex.org/W999",
                "doi": "https://doi.org/10.1000/foundational.999",
                "display_name": "Foundational Co-Cited Architecture",
                "publication_year": 2024,
                "cited_by_count": 500,
                "authorships": [{"author": {"display_name": "Carol Lee"}}],
                "primary_location": {"source": {"display_name": "NeurIPS", "type": "conference"}},
                "type": "article",
                "is_retracted": False,
            }

            def fake_http(url: str, *, headers: dict, timeout: float = 20.0, **kwargs: object):
                if "10.1000/seed.1" in url or "10.1000%2Fseed.1" in url:
                    return 200, json.dumps(oa_seed_1), None
                if "10.1000/seed.2" in url or "10.1000%2Fseed.2" in url:
                    return 200, json.dumps(oa_seed_2), None
                if "W999" in url:
                    return 200, json.dumps({"results": [oa_foundational]}), None
                return 200, json.dumps({"results": []}), None

            with mock.patch.object(lit_search, "http_get_text", side_effect=fake_http):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = lit_search.main(
                        [
                            str(proj),
                            "--co-citation",
                            "--min-co-citations",
                            "2",
                            "--sentinel-dois",
                            "10.1000/foundational.999,10.1000/missing.sentinel",
                            "--fail-on-missing-sentinels",
                        ]
                    )
            self.assertEqual(rc, 1, buf.getvalue())
            out = json.loads(buf.getvalue())
            self.assertEqual(out["candidates_added"], 1)
            self.assertEqual(out["sentinel_check"]["matched"], 1)
            self.assertEqual(out["sentinel_check"]["missing"], 1)
            self.assertEqual(out["sentinel_check"]["missing_items"], ["10.1000/missing.sentinel"])

            sl_rows = atomic_io.read_csv_rows(proj / "search_log.csv")
            self.assertTrue(any(r["search_method"] == "co_citation" for r in sl_rows))

    def test_review_status_project_summary_and_offline_doctor(self) -> None:
        buf_doc = io.StringIO()
        with redirect_stdout(buf_doc):
            rc_doc = review_status.main(["--doctor"])
        self.assertEqual(rc_doc, 0, buf_doc.getvalue())
        doc = json.loads(buf_doc.getvalue())
        self.assertEqual(doc["mode"], "doctor")
        self.assertTrue(doc["python"]["meets_min_3_8"])
        self.assertTrue(doc["bundled_contracts"]["datapackage_template_ok"])

        with temporary_directory() as directory:
            proj = Path(directory) / "status-proj"
            create_fixture(proj)
            buf_st = io.StringIO()
            with redirect_stdout(buf_st):
                rc_st = review_status.main([str(proj)])
            self.assertEqual(rc_st, 0, buf_st.getvalue())
            st = json.loads(buf_st.getvalue())
            self.assertEqual(st["mode"], "project_status")
            self.assertEqual(st["counts"]["candidates"], 1)
            self.assertEqual(st["counts"]["keep"], 1)
            self.assertIn("screening.csv", st["tables"])
            self.assertTrue(len(st["tables"]["screening.csv"]["sha256"]) == 16)


class V331DogfoodingRegressionTests(unittest.TestCase):
    def test_gbt7714_published_venue_precedes_arxiv_id(self) -> None:
        j_tag, _ = sync_derived._infer_gbt_type_and_online(
            "journal paper", "journal", "Advances in Space Research",
            "10.1016/j.asr.2023.03.036", "2203.04275", "", "https://doi.org/10.1016/j.asr.2023.03.036", "",
            profile="2025",
        )
        c_tag, _ = sync_derived._infer_gbt_type_and_online(
            "conference paper", "conference", "2022 IEEE Aerospace Conference",
            "10.1109/AERO53065.2022.9843439", "2110.03101", "", "https://doi.org/10.1109/AERO53065.2022.9843439", "",
            profile="2025",
        )
        pp_tag, _ = sync_derived._infer_gbt_type_and_online(
            "preprint", "preprint", "arXiv",
            "10.48550/arXiv.2612.07141", "2612.07141", "", "https://arxiv.org/abs/2612.07141", "",
            profile="2025",
        )
        self.assertEqual(j_tag, "J/OL")
        self.assertEqual(c_tag, "C/OL")
        self.assertEqual(pp_tag, "PP/OL")

    def test_review_lint_prisma_domain_entity_and_markdown_hash_section_heading(self) -> None:
        # PRISMA satellite/mission imagery should not trigger false systematic-review errors
        self.assertIsNone(
            review_lint.has_unnegated_systematic_claim(
                "同时，[1] 在 25 张 PRISMA 真实在轨影像上评估了泛化误差。Evaluated on PRISMA satellite imagery."
            )
        )
        # Genuine unnegated PRISMA systematic review claim must still be caught
        self.assertIsNotNone(
            review_lint.has_unnegated_systematic_claim(
                "We followed the PRISMA 2020 flow diagram to screen all databases."
            )
        )
        # Leading Markdown '#' markers in draft_section should match clean headings
        headings = ["5.1 源域可达泛化增益", "5.2 SPEED+ 跨文献可比性"]
        self.assertTrue(review_lint.draft_mentions_section("### 5.1 源域可达泛化增益", headings))
        self.assertTrue(review_lint.draft_mentions_section("## 5.2", headings))

    def test_numeric_grounding_hex_hash_leading_dot_and_glued_percent(self) -> None:
        # Hex commit hashes must not leak stray candidate numbers
        cands = verify_numeric_grounding.extract_candidate_numbers(
            "Official release commit `985d351f270b563794e360998c7b63c2ca593def` achieved .069 pose score and 34.7% reduction."
        )
        vals = {round(c.value, 4) for c in cands}
        self.assertIn(0.069, vals)
        self.assertIn(34.7, vals)
        self.assertNotIn(985.0, vals)
        self.assertNotIn(351.0, vals)
        self.assertNotIn(563794.0, vals)

        # Source extraction must parse both leading-dot decimals (.069) and PDF-glued percentages (of34.7%overthe)
        src_nums = verify_numeric_grounding.extract_numbers_from_raw_block(
            "Table II reports .069 and .087 on holdout; ablation shows an improvement of34.7%overthe baseline."
        )
        self.assertIn(0.069, src_nums)
        self.assertIn(0.087, src_nums)
        self.assertIn(34.7, src_nums)

    def test_fetch_open_fulltext_splits_roman_numeral_pdf_headings(self) -> None:
        pages = [
            "Title of Paper\nI. INTRODUCTION\nIntro text here.\nII. METHODOLOGY\nMethod details with equation 1.",
            "III. EXPERIMENTAL RESULTS\nResults on SPEED+ Lightbox 0.069.\nIV. CONCLUSION\nSummary text.",
        ]
        structured = fetch_open_fulltext.structure_pdf_pages(pages)
        sec_headings = [s["heading"] for s in structured["sections"]]
        self.assertTrue(any("I. INTRODUCTION" in h for h in sec_headings))
        self.assertTrue(any("II. METHODOLOGY" in h for h in sec_headings))
        self.assertTrue(any("III. EXPERIMENTAL RESULTS" in h for h in sec_headings))
        self.assertEqual(fetch_open_fulltext.classify_section_role("II. METHODOLOGY (p. 1)"), "high_value")
        self.assertEqual(fetch_open_fulltext.classify_section_role("I. INTRODUCTION (p. 1)"), "low_value")

    def test_lit_search_openalex_citations_sort_uses_relevance_pool_then_local_rerank(self) -> None:
        captured_urls: list[str] = []

        def fake_http(url: str, *, headers: dict, timeout: float = 20.0, **kwargs: object):
            captured_urls.append(url)
            payload = {
                "meta": {"count": 2},
                "results": [
                    {
                        "id": "https://openalex.org/W1",
                        "title": "Relevant Low Cited Paper",
                        "publication_year": 2025,
                        "cited_by_count": 12,
                        "doi": "https://doi.org/10.1000/low.1",
                        "authorships": [{"author": {"display_name": "Alice Smith"}}],
                        "primary_location": {"source": {"display_name": "Journal A", "type": "journal"}},
                    },
                    {
                        "id": "https://openalex.org/W2",
                        "title": "Relevant High Cited Paper",
                        "publication_year": 2024,
                        "cited_by_count": 250,
                        "doi": "https://doi.org/10.1000/high.2",
                        "authorships": [{"author": {"display_name": "Bob Jones"}}],
                        "primary_location": {"source": {"display_name": "Journal B", "type": "journal"}},
                    },
                ],
            }
            return 200, json.dumps(payload), None

        with mock.patch.object(lit_search, "http_get_text", side_effect=fake_http):
            items, total, err = lit_search.search_openalex(
                "spacecraft monocular pose",
                start_year=2022,
                end_year=2026,
                max_results=5,
                sort_by="citations",
                headers={},
                mailto=None,
                timeout=5.0,
            )
        self.assertIsNone(err)
        self.assertEqual(total, 2)
        # Must NOT send global cited_by_count:desc to OpenAlex; instead rerank relevance pool locally
        self.assertTrue(captured_urls and "sort=cited_by_count" not in captured_urls[0])
        self.assertIn("per-page=25", captured_urls[0])
        self.assertEqual(items[0]["title"], "Relevant High Cited Paper")
        self.assertEqual(items[1]["title"], "Relevant Low Cited Paper")


if __name__ == "__main__":
    unittest.main()
