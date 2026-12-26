#!/usr/bin/env python3
"""Bind real JSON/CSV experiment run logs by SHA-256 into ablation_matrix.csv and render verified tables."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_csv,
    atomic_write_text,
    read_csv_rows,
    sha256_file,
)
from evidence_core.bus_schema import record_verification_tool  # noqa: E402

ABLATION_COLUMNS = [
    "ablation_id",
    "component_or_factor",
    "variant_name",
    "hypothesis_tested",
    "held_constant",
    "primary_metric",
    "expected_direction",
    "log_source_path",
    "log_sha256",
    "observed_value",
    "human_closed",
    "notes",
]
LATEX_ESCAPE_MAP = {
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
}


def _extract_from_log(log_path: Path, selector: object) -> str:
    if log_path.suffix.lower() == ".json":
        payload = json.loads(log_path.read_text(encoding="utf-8"))
        key_path = str(selector["json_path"] if isinstance(selector, dict) else selector)
        cur: object = payload
        for part in key_path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
                cur = cur[int(part)]
            else:
                raise KeyError(f"Key path '{key_path}' not found in {log_path}")
        return str(cur)

    rows = read_csv_rows(log_path)
    if not isinstance(selector, dict):
        raise ValueError("CSV log selector must be an object {'filter_col': ..., 'filter_val': ..., 'value_col': ...}")
    fcol = str(selector.get("filter_col") or "")
    fval = str(selector.get("filter_val") or "")
    vcol = str(selector.get("value_col") or "")
    for row in rows:
        if (row.get(fcol) or "").strip() == fval:
            if vcol not in row:
                raise KeyError(f"Column '{vcol}' missing from {log_path}")
            return str(row[vcol]).strip()
    raise KeyError(f"No CSV row matching {fcol}='{fval}' in {log_path}")


def _escape_latex(text: str) -> str:
    return "".join(LATEX_ESCAPE_MAP.get(ch, ch) for ch in (text or ""))


def _render_markdown_table(rows: list[dict[str, str]]) -> str:
    lines = [
        "| ID | Variant | Component / Factor | Primary Metric | Observed Value | Log SHA-256 (prefix) |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        sha_short = (r.get("log_sha256") or "")[:12] or "pending"
        obs = (r.get("observed_value") or "").strip() or "pending"
        lines.append(
            f"| {r.get('ablation_id', '')} | {r.get('variant_name', '')} | {r.get('component_or_factor', '')} | "
            f"{r.get('primary_metric', '')} | {obs} | `{sha_short}` |"
        )
    return "\n".join(lines) + "\n"


def _render_latex_table(rows: list[dict[str, str]]) -> str:
    lines = [
        r"\begin{tabular}{llllr}",
        r"\hline",
        r"ID & Variant & Component & Metric & Observed \\",
        r"\hline",
    ]
    for r in rows:
        obs = (r.get("observed_value") or "").strip() or "--"
        lines.append(
            f"{_escape_latex(r.get('ablation_id', ''))} & "
            f"{_escape_latex(r.get('variant_name', ''))} & "
            f"{_escape_latex(r.get('component_or_factor', ''))} & "
            f"{_escape_latex(r.get('primary_metric', ''))} & "
            f"{_escape_latex(obs)} \\\\"
        )
    lines.extend([r"\hline", r"\end{tabular}"])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--log-file", help="Path to JSON or CSV experiment run receipt")
    parser.add_argument("--mapping-json", help="JSON file mapping ablation_id to selector in --log-file")
    parser.add_argument("--verify-only", action="store_true", help="Verify populated observed_value rows against on-disk log SHA-256")
    parser.add_argument("--render-md", help="Optional output path for rendered Markdown results table")
    parser.add_argument("--render-latex", help="Optional output path for rendered LaTeX tabular snippet")
    parser.add_argument("--dry-run", action="store_true", help="Preview bindings without writing files")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    exp_dir = project / "exp_plan"
    ab_path = exp_dir / "ablation_matrix.csv"
    if not ab_path.is_file():
        print(json.dumps({"status": "error", "error": f"Missing {ab_path}"}, ensure_ascii=False))
        return 1

    rows = read_csv_rows(ab_path)

    if args.verify_only:
        errors: list[str] = []
        verified_count = 0
        for r in rows:
            aid = (r.get("ablation_id") or "").strip() or "?"
            obs = (r.get("observed_value") or "").strip()
            lpath = (r.get("log_source_path") or "").strip()
            lsha = (r.get("log_sha256") or "").strip()
            if not obs:
                continue
            if not lpath or not re.fullmatch(r"[0-9a-f]{64}", lsha):
                errors.append(f"{aid}: observed_value='{obs}' lacks valid log_source_path or 64-hex log_sha256")
                continue
            resolved = (project / lpath).resolve() if not Path(lpath).is_absolute() else Path(lpath).resolve()
            if not resolved.is_file():
                errors.append(f"{aid}: referenced log file does not exist: {lpath}")
                continue
            actual_sha = sha256_file(resolved)
            if actual_sha != lsha:
                errors.append(f"{aid}: log SHA-256 mismatch for {lpath} (expected {lsha[:12]}, got {actual_sha[:12]})")
                continue
            verified_count += 1
        ok = len(errors) == 0
        print(
            json.dumps(
                {
                    "status": "pass" if ok else "fail",
                    "verified_rows": verified_count,
                    "errors": errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if ok else 1

    if not args.log_file or not args.mapping_json:
        print(json.dumps({"status": "error", "error": "Provide --log-file and --mapping-json (or --verify-only)"}, ensure_ascii=False))
        return 1

    log_path = Path(args.log_file).expanduser().resolve()
    map_path = Path(args.mapping_json).expanduser().resolve()
    if not log_path.is_file() or not map_path.is_file():
        print(json.dumps({"status": "error", "error": "Log file or mapping JSON file does not exist"}, ensure_ascii=False))
        return 1

    digest = sha256_file(log_path)
    try:
        rel_log = str(log_path.relative_to(project)).replace("\\", "/")
    except ValueError:
        rel_log = str(log_path)

    mapping = json.loads(map_path.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict):
        print(json.dumps({"status": "error", "error": "mapping-json must contain a JSON object"}, ensure_ascii=False))
        return 1

    updated = 0
    try:
        for r in rows:
            aid = (r.get("ablation_id") or "").strip()
            if aid in mapping:
                val = _extract_from_log(log_path, mapping[aid])
                r["observed_value"] = val
                r["log_source_path"] = rel_log
                r["log_sha256"] = digest
                updated += 1
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "error": f"Log extraction failed: {exc}"}, ensure_ascii=False))
        return 1

    if not args.dry_run:
        atomic_write_csv(ab_path, ABLATION_COLUMNS, rows, project_dir=project, caller="bind_exp_logs.py")
        if args.render_md:
            atomic_write_text(Path(args.render_md).expanduser().resolve(), _render_markdown_table(rows), project_dir=project, caller="bind_exp_logs.py")
        if args.render_latex:
            atomic_write_text(Path(args.render_latex).expanduser().resolve(), _render_latex_table(rows), project_dir=project, caller="bind_exp_logs.py")
        record_verification_tool(exp_dir / "exp_metadata.json", "bind_exp_logs.py")

    print(
        json.dumps(
            {
                "status": "ok",
                "dry_run": bool(args.dry_run),
                "updated_rows": updated,
                "log_source_path": rel_log,
                "log_sha256": digest,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
