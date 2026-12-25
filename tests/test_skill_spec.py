"""Automated package specification and doc-code consistency tests for evidence-lit-review."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from scripts.schema import CSV_SCHEMAS, DATAPACKAGE_TEMPLATE_PATH, ENUM_SCHEMAS, HUMAN_VERIFICATION_STATUSES

PRE_RENAME_CHECKOUT_NAMES = {"lit-review-v2", "lit-review-v2-codex-skill"}
ALL_CLI_SCRIPTS = (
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
)
PORTABLE_FRONTMATTER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def parse_simple_yaml(raw: str) -> dict:
    """Parse flat and one-level nested YAML key/value mappings using only the stdlib."""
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


def load_skill_frontmatter() -> tuple[dict, str]:
    text = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
    parts = re.split(r"^---\s*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) < 3:
        raise AssertionError("SKILL.md is missing valid '---' YAML frontmatter delimiters")
    return parse_simple_yaml(parts[1]), parts[2]


class SkillSpecTests(unittest.TestCase):
    def test_skill_md_frontmatter_meets_open_spec(self) -> None:
        fm, _ = load_skill_frontmatter()
        name = fm.get("name", "")
        self.assertEqual(name, "evidence-lit-review")
        self.assertTrue(1 <= len(name) <= 64)
        self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertTrue(
            PACKAGE_ROOT.name == name
            or PACKAGE_ROOT.name.startswith(f"{name}-")
            or PACKAGE_ROOT.name in PRE_RENAME_CHECKOUT_NAMES,
            f"Directory '{PACKAGE_ROOT.name}' should match skill name '{name}' (or transitional repo checkout)",
        )

        self.assertTrue(
            set(fm.keys()).issubset(PORTABLE_FRONTMATTER_KEYS),
            f"Non-portable frontmatter keys found: {set(fm.keys()) - PORTABLE_FRONTMATTER_KEYS}",
        )
        desc = fm.get("description", "")
        self.assertTrue(220 <= len(desc) <= 420, f"description length {len(desc)} outside dual-zone 220-420 budget")
        self.assertNotIn("<", desc, "description must not contain '<' angle brackets")
        self.assertNotIn(">", desc, "description must not contain '>' angle brackets")
        self.assertTrue(desc.startswith("Builds "), "description should use third-person present tense")
        self.assertRegex(desc[:160], r"[\u4e00-\u9fff]", "first 160-char safe prefix must include Chinese trigger anchor")
        self.assertIn("Use when", desc)
        self.assertIn("Do not use", desc)

        self.assertTrue(fm.get("license"))
        self.assertTrue((PACKAGE_ROOT / "LICENSE").is_file())

        compat = fm.get("compatibility", "")
        self.assertTrue(1 <= len(compat) <= 500)

        meta = fm.get("metadata", {})
        self.assertIsInstance(meta, dict)
        self.assertRegex(meta.get("version", ""), r"^\d+\.\d+\.\d+$")
        self.assertTrue(meta.get("author"))
        self.assertTrue(meta.get("short-description"))

    def test_skill_md_is_concise_and_free_of_hardcoded_years(self) -> None:
        text = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 80, f"SKILL.md grew too long ({len(lines)} lines; keep <= 80)")
        self.assertEqual(
            re.findall(r"\b202[4-9]\b", text),
            [],
            "SKILL.md should avoid hardcoded calendar years that cause temporal rot",
        )

    def test_internal_markdown_links_resolve_and_stay_shallow(self) -> None:
        files_to_check = [PACKAGE_ROOT / "SKILL.md", *sorted((PACKAGE_ROOT / "references").glob("*.md"))]
        for md_path in files_to_check:
            text = md_path.read_text(encoding="utf-8")
            for match in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", text):
                target = match.group(2)
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                rel = target.split("#")[0]
                resolved = (md_path.parent / rel).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken link '{target}' in {md_path.relative_to(PACKAGE_ROOT)}",
                )
                if md_path.name == "SKILL.md" and rel.startswith("references/"):
                    self.assertEqual(
                        len(Path(rel).parts),
                        2,
                        f"Reference link '{rel}' in SKILL.md should stay one level deep",
                    )

    def test_openai_yaml_aligns_with_skill_md(self) -> None:
        fm, _ = load_skill_frontmatter()
        openai_raw = (PACKAGE_ROOT / "agents" / "openai.yaml").read_text(encoding="utf-8")
        openai_cfg = parse_simple_yaml(openai_raw)
        iface = openai_cfg.get("interface", {})
        self.assertIsInstance(iface, dict)
        self.assertEqual(iface.get("display_name"), "Evidence Lit Review")
        self.assertEqual(iface.get("short_description"), fm["metadata"]["short-description"])
        self.assertIn(f"${fm['name']}", iface.get("default_prompt", ""))

    def test_schemas_md_columns_exact_match_schema_py(self) -> None:
        schemas_md = (PACKAGE_ROOT / "references" / "schemas.md").read_text(encoding="utf-8")
        self.assertNotIn("claim_confidence.csv", schemas_md)
        for filename, code_cols in CSV_SCHEMAS.items():
            match = re.search(rf"{re.escape(filename)}:\s*\n([^\n]+)", schemas_md)
            if not match:
                match = re.search(rf"`{re.escape(filename)}`.*?```text\s*\n([^\n]+)", schemas_md, flags=re.S)
            self.assertIsNotNone(match, f"Could not find column list for {filename} in references/schemas.md")
            doc_cols = [c.strip() for c in match.group(1).split(",")]
            self.assertEqual(code_cols, doc_cols, f"Column mismatch for {filename} between schema.py and schemas.md")

    def test_enum_schemas_documented_in_schemas_md(self) -> None:
        schemas_md = (PACKAGE_ROOT / "references" / "schemas.md").read_text(encoding="utf-8")
        for filename, col_map in ENUM_SCHEMAS.items():
            for col, allowed in col_map.items():
                self.assertIn(f"`{col}`", schemas_md, f"Enum column '{col}' ({filename}) missing from schemas.md")
                for val in sorted(allowed):
                    self.assertIn(
                        f"`{val}`",
                        schemas_md,
                        f"Enum value '{val}' for {filename}.{col} missing from schemas.md",
                    )
        for hvs in sorted(HUMAN_VERIFICATION_STATUSES):
            self.assertIn(f"`{hvs}`", schemas_md)

    def test_changelog_records_current_version(self) -> None:
        fm, _ = load_skill_frontmatter()
        version = fm["metadata"]["version"]
        changelog = (PACKAGE_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{version}]", changelog)

    def test_all_cli_scripts_and_references_are_linked_in_skill_md(self) -> None:
        skill_md = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for script_name in ALL_CLI_SCRIPTS:
            self.assertIn(f"({script_name})", skill_md, f"{script_name} should be linked from SKILL.md")
            self.assertTrue((PACKAGE_ROOT / script_name).is_file())
        for ref_name in (
            "references/workflow.md",
            "references/schemas.md",
            "references/mini-example.md",
            "references/scripts-cli.md",
            "references/mcp-integration.md",
            "references/map-reduce-protocol.md",
        ):
            self.assertIn(f"({ref_name})", skill_md, f"{ref_name} should be linked from SKILL.md")
            self.assertTrue((PACKAGE_ROOT / ref_name).is_file())

    def test_all_scripts_run_under_python_isolated_mode(self) -> None:
        """Verify every CLI script executes --help cleanly under `python -I` isolated mode."""
        for rel_script in ALL_CLI_SCRIPTS:
            script_path = PACKAGE_ROOT / rel_script
            proc = subprocess.run(
                [sys.executable, "-I", str(script_path), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"`python -I {rel_script} --help` failed (rc={proc.returncode}): {proc.stderr}",
            )
            self.assertIn("usage:", proc.stdout.lower(), f"Missing usage output for {rel_script}")

    def test_scripts_cli_md_matches_argparse_flags(self) -> None:
        """Bidirectional Doc-Script contract check: documented CLI flags match real argparse flags."""
        cli_doc = (PACKAGE_ROOT / "references" / "scripts-cli.md").read_text(encoding="utf-8")
        sections = re.split(r"(?m)^##\s+\d+\.\s+", cli_doc)[1:]
        doc_by_script: dict[str, str] = {}
        for sec in sections:
            m = re.search(r"\(`([a-z0-9_]+\.py)`\)", sec.splitlines()[0])
            if m:
                doc_by_script[m.group(1)] = sec

        for rel_script in ALL_CLI_SCRIPTS:
            fname = Path(rel_script).name
            self.assertIn(fname, doc_by_script, f"{fname} missing section in references/scripts-cli.md")
            wide_env = dict(os.environ)
            wide_env["COLUMNS"] = "240"
            proc = subprocess.run(
                [sys.executable, "-I", str(PACKAGE_ROOT / rel_script), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=wide_env,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0)
            actual_flags = set(re.findall(r"--[a-z][a-z0-9\-]+", proc.stdout)) - {"--help"}
            doc_flags = set(re.findall(r"--[a-z][a-z0-9\-]+", doc_by_script[fname])) - {"--help"}
            stale_doc_flags = doc_flags - actual_flags
            missing_doc_flags = actual_flags - doc_flags
            self.assertEqual(
                stale_doc_flags,
                set(),
                f"{fname} documents non-existent CLI flag(s) in scripts-cli.md: {sorted(stale_doc_flags)}",
            )
            self.assertEqual(
                missing_doc_flags,
                set(),
                f"{fname} has undocumented argparse flag(s) missing from scripts-cli.md: {sorted(missing_doc_flags)}",
            )

    def test_datapackage_v3_matches_schema_py(self) -> None:
        self.assertTrue(DATAPACKAGE_TEMPLATE_PATH.is_file(), "scripts/datapackage_v3.json must exist")
        dp = json.loads(DATAPACKAGE_TEMPLATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(dp.get("bus_schema_version"), "3.0")
        resources = {r["path"]: r for r in dp.get("resources") or []}
        self.assertEqual(set(resources.keys()), set(CSV_SCHEMAS.keys()))
        for table_name, cols in CSV_SCHEMAS.items():
            dp_fields = [f["name"] for f in resources[table_name]["schema"]["fields"]]
            self.assertEqual(dp_fields, cols, f"datapackage_v3.json columns mismatch for {table_name}")
            enum_map = ENUM_SCHEMAS.get(table_name, {})
            field_by_name = {f["name"]: f for f in resources[table_name]["schema"]["fields"]}
            for col, allowed in enum_map.items():
                dp_enum = set((field_by_name[col].get("constraints") or {}).get("enum") or [])
                self.assertEqual(dp_enum, allowed, f"datapackage_v3.json enum mismatch for {table_name}.{col}")

    def test_bilingual_readme_version_and_anchors_synced(self) -> None:
        fm, _ = load_skill_frontmatter()
        version = fm["metadata"]["version"]
        for readme_name in ("README.md", "README.zh-CN.md"):
            text = (PACKAGE_ROOT / readme_name).read_text(encoding="utf-8")
            self.assertIn(f"v{version}", text, f"{readme_name} missing current version v{version}")
            for script_name in ALL_CLI_SCRIPTS:
                self.assertIn(script_name, text, f"{readme_name} missing reference to {script_name}")

    def test_evals_json_matches_skill_and_benchmark_contract(self) -> None:
        fm, _ = load_skill_frontmatter()
        evals_path = PACKAGE_ROOT / "evals" / "evals.json"
        self.assertTrue(evals_path.is_file(), "evals/evals.json must exist")
        payload = json.loads(evals_path.read_text(encoding="utf-8"))
        self.assertEqual(payload.get("skill_name"), fm["name"])
        self.assertEqual(payload.get("version"), fm["metadata"]["version"])

        triggers = payload.get("trigger_evals", [])
        self.assertEqual(len(triggers), 30)
        ids = {item["id"] for item in triggers}
        self.assertEqual(len(ids), 30)
        cats = [item["category"] for item in triggers]
        self.assertEqual(cats.count("positive"), 10)
        self.assertEqual(cats.count("negative"), 10)
        self.assertEqual(cats.count("boundary"), 10)
        langs = {item["lang"] for item in triggers}
        self.assertEqual(langs, {"zh", "en"})
        for item in triggers:
            self.assertIsInstance(item.get("should_trigger"), bool)
            self.assertTrue(item.get("prompt"))
            self.assertTrue(item.get("rationale"))

        exec_evals = payload.get("execution_evals", [])
        self.assertGreaterEqual(len(exec_evals), 4)
        for item in exec_evals:
            self.assertTrue(item.get("id"))
            self.assertTrue(item.get("prompt"))
            self.assertIsInstance(item.get("assertions"), list)
            self.assertGreaterEqual(len(item["assertions"]), 2)


if __name__ == "__main__":
    unittest.main()
