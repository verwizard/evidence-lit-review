"""Tier-0 Monorepo specification, vendoring, manifest, standalone-isolation, and doc-script contract tests."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages"))

from evidence_core.bus_schema import (  # noqa: E402
    CSV_SCHEMAS,
    DATAPACKAGE_TEMPLATE_PATH,
    ENUM_SCHEMAS,
    HUMAN_VERIFICATION_STATUSES,
)

PORTABLE_FRONTMATTER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
AP_ALLOWED_TOP_KEYS = {
    "$schema", "name", "version", "description", "author",
    "license", "homepage", "repository", "keywords", "skills", "mcp",
}
SKILL_SPECS = {
    "evidence-lit-review": {
        "display_name": "Evidence Lit Review",
        "cli_doc": "references/scripts-cli.md",
        "scripts": (
            "scripts/init_review_project.py",
            "scripts/review_status.py",
            "scripts/lit_search.py",
            "scripts/fetch_open_fulltext.py",
            "scripts/plan_extract_batches.py",
            "scripts/upsert_records.py",
            "scripts/sync_derived.py",
            "scripts/verify_numeric_grounding.py",
            "scripts/verify_citations.py",
            "scripts/review_lint.py",
            "scripts/migrate_v2_to_v3.py",
        ),
        "references": (
            "references/workflow.md",
            "references/schemas.md",
            "references/mini-example.md",
            "references/scripts-cli.md",
            "references/mcp-integration.md",
            "references/map-reduce-protocol.md",
        ),
    },
    "evidence-exp-architect": {
        "display_name": "Evidence Exp Architect",
        "cli_doc": "references/templates-dual-mode.md",
        "scripts": (
            "scripts/init_exp_plan.py",
            "scripts/novelty_probe.py",
            "scripts/gate.py",
            "scripts/bind_exp_logs.py",
            "scripts/exp_plan_lint.py",
        ),
        "references": (
            "references/ideation-protocol.md",
            "references/mve-preregistration.md",
            "references/templates-dual-mode.md",
        ),
    },
    "evidence-related-work": {
        "display_name": "Evidence Related Work",
        "cli_doc": "references/dual-genre-gbt2025.md",
        "scripts": (
            "scripts/init_related_work.py",
            "scripts/gate.py",
            "scripts/compile_bib_subset.py",
            "scripts/export_docx_thesis.py",
            "scripts/related_work_lint.py",
        ),
        "references": (
            "references/cars-rhetoric-rules.md",
            "references/dual-genre-gbt2025.md",
        ),
    },
    "evidence-survey-architect": {
        "display_name": "Evidence Survey Architect",
        "cli_doc": "references/master-longtable-spec.md",
        "scripts": (
            "scripts/init_survey.py",
            "scripts/check_taxonomy_coverage.py",
            "scripts/check_notation_drift.py",
            "scripts/gate.py",
            "scripts/compile_master_table.py",
            "scripts/survey_lint.py",
        ),
        "references": (
            "references/taxonomy-dag-guide.md",
            "references/notation-dsl-spec.md",
            "references/master-longtable-spec.md",
        ),
    },
}


def parse_simple_yaml(raw: str) -> dict:
    data: dict = {}
    current_map: str | None = None
    for line in raw.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if re.match(r"^\s+", line) and current_map is not None:
            k, _, v = line.strip().partition(":")
            data[current_map][k.strip()] = v.strip().strip('"').strip("'")
        else:
            k, _, v = line.partition(":")
            key = k.strip()
            val = v.strip()
            if val == "":
                data[key] = {}
                current_map = key
            else:
                data[key] = val.strip('"').strip("'")
                current_map = None
    return data


def load_skill_frontmatter(skill_dir: Path) -> tuple[dict, str]:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    parts = re.split(r"^---\s*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) < 3:
        raise AssertionError(f"{skill_dir.name}/SKILL.md missing YAML frontmatter")
    return parse_simple_yaml(parts[1]), parts[2]


class RepoContractTests(unittest.TestCase):
    def test_vendor_sync_and_manifests_have_zero_drift(self) -> None:
        for tool in ("tools/vendor_sync.py", "tools/sync_manifests.py"):
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / tool), "--check"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"{tool} --check failed: {proc.stdout} {proc.stderr}")

        ap = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertTrue(set(ap.keys()).issubset(AP_ALLOWED_TOP_KEYS))
        self.assertEqual(
            ap["skills"],
            [
                "skills/evidence-lit-review",
                "skills/evidence-exp-architect",
                "skills/evidence-related-work",
                "skills/evidence-survey-architect",
            ],
        )

        mp = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(
            mp["plugins"][0]["skills"],
            [
                "./skills/evidence-lit-review",
                "./skills/evidence-exp-architect",
                "./skills/evidence-related-work",
                "./skills/evidence-survey-architect",
            ],
        )

    def test_governance_files_agents_budget_and_ten_adrs_present(self) -> None:
        agents_path = REPO_ROOT / "AGENTS.md"
        self.assertTrue(agents_path.is_file())
        self.assertLess(agents_path.stat().st_size, 2048, "AGENTS.md must remain < 2 KB")
        for req in ("CLAUDE.md", "CITATION.cff", "CONTRIBUTING.md", "LICENSE", "docs/ARCHITECTURE.md"):
            self.assertTrue((REPO_ROOT / req).is_file(), f"Missing {req}")
        adrs = sorted((REPO_ROOT / "docs" / "adr").glob("00*.md"))
        self.assertEqual(len(adrs), 10, f"Expected 10 ADR files, found {len(adrs)}")

    def test_every_skill_meets_open_standard_frontmatter_and_link_budgets(self) -> None:
        ver = json.loads((REPO_ROOT / "VERSION.json").read_text(encoding="utf-8"))["version"]
        actual_skill_dirs = sorted(p.name for p in (REPO_ROOT / "skills").iterdir() if p.is_dir())
        self.assertEqual(actual_skill_dirs, sorted(SKILL_SPECS.keys()), "No empty stub skills allowed in skills/")

        for sname, spec in SKILL_SPECS.items():
            sdir = REPO_ROOT / "skills" / sname
            fm, _ = load_skill_frontmatter(sdir)
            self.assertEqual(fm.get("name"), sname)
            self.assertTrue(set(fm.keys()).issubset(PORTABLE_FRONTMATTER_KEYS))

            desc = fm.get("description", "")
            self.assertTrue(220 <= len(desc) <= 420, f"{sname} description length {len(desc)} outside 220-420")
            self.assertNotIn("<", desc)
            self.assertNotIn(">", desc)
            self.assertRegex(desc[:160], r"[\u4e00-\u9fff]", f"{sname} missing Chinese trigger anchor in first 160 chars")
            self.assertIn("Use when", desc)
            self.assertIn("Do not use", desc)
            self.assertEqual(fm["metadata"]["version"], ver)

            raw_md = (sdir / "SKILL.md").read_text(encoding="utf-8")
            self.assertLessEqual(len(raw_md.splitlines()), 80, f"{sname}/SKILL.md exceeds 80 lines")
            self.assertEqual(re.findall(r"\b202[4-9]\b", raw_md), [], f"{sname}/SKILL.md has hardcoded calendar year")

            # Check openai.yaml alignment
            openai_cfg = parse_simple_yaml((sdir / "agents" / "openai.yaml").read_text(encoding="utf-8"))
            iface = openai_cfg.get("interface", {})
            self.assertEqual(iface.get("display_name"), spec["display_name"])
            self.assertEqual(iface.get("short_description"), fm["metadata"]["short-description"])
            self.assertIn(f"${sname}", iface.get("default_prompt", ""))

            # Check SKILL.md links & 1-hop references
            for sc in spec["scripts"]:
                self.assertIn(f"({sc})", raw_md, f"{sname}/SKILL.md missing link to {sc}")
                self.assertTrue((sdir / sc).is_file())
            for rf in spec["references"]:
                self.assertIn(f"({rf})", raw_md, f"{sname}/SKILL.md missing link to {rf}")
                rpath = sdir / rf
                self.assertTrue(rpath.is_file())
                if sname in {"evidence-exp-architect", "evidence-related-work", "evidence-survey-architect"}:
                    r_lines = rpath.read_text(encoding="utf-8").splitlines()
                    self.assertLessEqual(len(r_lines), 300, f"{rf} exceeds 300 lines")
                    self.assertIn("Table of Contents", "\n".join(r_lines[:15]), f"{rf} missing top Table of Contents")

            for md_path in [sdir / "SKILL.md", *(sdir / "references").glob("*.md")]:
                txt = md_path.read_text(encoding="utf-8")
                for m in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", txt):
                    target = m.group(2)
                    if target.startswith(("http://", "https://", "mailto:", "#")):
                        continue
                    rel = target.split("#")[0]
                    self.assertTrue((md_path.parent / rel).resolve().exists(), f"Broken link '{target}' in {md_path}")

    def test_bidirectional_doc_argparse_parity_for_all_twenty_one_scripts(self) -> None:
        for sname, spec in SKILL_SPECS.items():
            sdir = REPO_ROOT / "skills" / sname
            cli_doc = (sdir / spec["cli_doc"]).read_text(encoding="utf-8")
            sections = re.split(r"(?m)^##\s+\d+\.\s+", cli_doc)[1:]
            doc_by_script: dict[str, str] = {}
            for sec in sections:
                m = re.search(r"\(`([a-z0-9_]+\.py)`\)", sec.splitlines()[0])
                if m:
                    doc_by_script[m.group(1)] = sec

            for rel_script in spec["scripts"]:
                fname = Path(rel_script).name
                self.assertIn(fname, doc_by_script, f"{sname}: {fname} missing section in {spec['cli_doc']}")
                wide_env = dict(os.environ)
                wide_env["COLUMNS"] = "240"
                proc = subprocess.run(
                    [sys.executable, "-I", str(sdir / rel_script), "--help"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=wide_env,
                    timeout=15,
                )
                self.assertEqual(proc.returncode, 0, f"{sname}/{rel_script} --help failed: {proc.stderr}")
                actual_flags = set(re.findall(r"--[a-z][a-z0-9\-]+", proc.stdout)) - {"--help"}
                doc_flags = set(re.findall(r"--[a-z][a-z0-9\-]+", doc_by_script[fname])) - {"--help"}
                self.assertEqual(doc_flags - actual_flags, set(), f"{sname}/{fname} stale doc flags: {doc_flags - actual_flags}")
                self.assertEqual(actual_flags - doc_flags, set(), f"{sname}/{fname} undocumented flags: {actual_flags - doc_flags}")

    def test_standalone_single_skill_copy_runs_outside_monorepo_under_python_isolated_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="standalone_skill_") as tmpdir:
            for sname, spec in SKILL_SPECS.items():
                isolated_skill = Path(tmpdir) / sname
                shutil.copytree(REPO_ROOT / "skills" / sname, isolated_skill)
                for rel_script in spec["scripts"]:
                    proc = subprocess.run(
                        [sys.executable, "-I", str(isolated_skill / rel_script), "--help"],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        cwd=tmpdir,
                        timeout=15,
                    )
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"Standalone isolated copy failed for {sname}/{rel_script}: {proc.stderr}",
                    )

    def test_datapackage_schemas_md_readmes_changelog_and_evals_parity(self) -> None:
        ver = json.loads((REPO_ROOT / "VERSION.json").read_text(encoding="utf-8"))["version"]
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{ver}]", changelog)

        # Datapackage vs bus_schema.py
        dp = json.loads(DATAPACKAGE_TEMPLATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(dp.get("bus_schema_version"), "3.0")
        resources = {r["path"]: r for r in dp.get("resources") or []}
        self.assertEqual(set(resources.keys()), set(CSV_SCHEMAS.keys()))
        for tname, cols in CSV_SCHEMAS.items():
            self.assertEqual([f["name"] for f in resources[tname]["schema"]["fields"]], cols)

        # schemas.md vs bus_schema.py
        schemas_md = (REPO_ROOT / "skills" / "evidence-lit-review" / "references" / "schemas.md").read_text(encoding="utf-8")
        for filename, code_cols in CSV_SCHEMAS.items():
            m = re.search(rf"{re.escape(filename)}:\s*\n([^\n]+)", schemas_md) or re.search(
                rf"`{re.escape(filename)}`.*?```text\s*\n([^\n]+)", schemas_md, flags=re.S
            )
            self.assertIsNotNone(m, f"{filename} missing in schemas.md")
            self.assertEqual(code_cols, [c.strip() for c in m.group(1).split(",")])
        for filename, col_map in ENUM_SCHEMAS.items():
            for col, allowed in col_map.items():
                self.assertIn(f"`{col}`", schemas_md)
                for val in sorted(allowed):
                    self.assertIn(f"`{val}`", schemas_md)
        for hvs in sorted(HUMAN_VERIFICATION_STATUSES):
            self.assertIn(f"`{hvs}`", schemas_md)

        # Bilingual READMEs & Evals
        for rname in ("README.md", "README.zh-CN.md"):
            rtxt = (REPO_ROOT / rname).read_text(encoding="utf-8")
            self.assertIn(f"v{ver}", rtxt)
            for sname, spec in SKILL_SPECS.items():
                for sc in spec["scripts"]:
                    self.assertIn(f"skills/{sname}/{sc}", rtxt, f"{rname} missing skills/{sname}/{sc}")

        for sname in SKILL_SPECS:
            ep = REPO_ROOT / "evals" / sname / "evals.json"
            self.assertTrue(ep.is_file())
            payload = json.loads(ep.read_text(encoding="utf-8"))
            self.assertEqual(payload["skill_name"], sname)
            self.assertEqual(payload["version"], ver)
            triggers = payload.get("trigger_evals", [])
            self.assertEqual(len(triggers), 30)
            cats = [t["category"] for t in triggers]
            self.assertEqual((cats.count("positive"), cats.count("negative"), cats.count("boundary")), (10, 10, 10))
            self.assertEqual({t["lang"] for t in triggers}, {"zh", "en"})
            self.assertGreaterEqual(len(payload.get("execution_evals", [])), 4)

    def test_public_offline_showcase_passes_suite_blind_audit_and_size_budget(self) -> None:
        showcase = REPO_ROOT / "examples" / "showcase" / "toy_arxiv_rag_dg"
        self.assertTrue(showcase.is_dir(), "Missing examples/showcase/toy_arxiv_rag_dg")
        total_bytes = sum(p.stat().st_size for p in showcase.rglob("*") if p.is_file())
        self.assertLessEqual(total_bytes, 150 * 1024, f"Showcase grew too large: {total_bytes} bytes (> 150 KB)")

        proc = subprocess.run(
            [sys.executable, "-I", str(REPO_ROOT / "tools" / "audit_gate.py"), str(showcase), "--target", "all", "--strict"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"Showcase blind audit failed: {proc.stdout} {proc.stderr}")
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["status"], "pass")
        self.assertEqual(rep["summary"]["total_errors"], 0)
        self.assertEqual(rep["summary"]["total_warnings"], 0)
        self.assertEqual(
            rep["summary"]["stages_audited"],
            [
                "evidence-lit-review",
                "evidence-exp-architect",
                "evidence-related-work",
                "evidence-survey-architect",
            ],
        )
        self.assertEqual(rep["summary"]["cross_stage_hash_drifts"], [])


if __name__ == "__main__":
    unittest.main()
