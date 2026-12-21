#!/usr/bin/env python3
"""Schema-validated JSON/JSONL incremental upsert utility for evidence-lit-review v3.0 CSV tables."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

try:
    from schema import CSV_SCHEMAS, ENUM_SCHEMAS
except ImportError:  # pragma: no cover
    from .schema import CSV_SCHEMAS, ENUM_SCHEMAS

PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "screening.csv": ("record_id",),
    "evidence_table.csv": ("record_id",),
    "reference_map.csv": ("record_id",),
    "claim_registry.csv": ("claim_id",),
    "search_log.csv": ("search_id",),
    "comparison_matrix.csv": ("comparison_id",),
    "conflict_matrix.csv": ("conflict_id",),
    "evidence_matrix_by_route.csv": ("route_id",),
    "coverage_audit.csv": ("dimension", "value"),
    "bibliometrics.csv": ("record_id",),
}


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def stringify_value(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, list):
        return ", ".join(str(item).strip() for item in val if item is not None and str(item).strip())
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def parse_input_records(raw_text: str) -> list[dict[str, object]]:
    text = (raw_text or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Try JSONL (one JSON object per non-empty line)
        rows: list[dict[str, object]] = []
        for idx, line in enumerate(text.splitlines(), start=1):
            ln = line.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON/JSONL on line {idx}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"JSONL line {idx} must be a JSON object")
            rows.append(obj)
        return rows

    if isinstance(parsed, list):
        for idx, item in enumerate(parsed, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"JSON array element {idx} must be an object")
        return parsed
    if isinstance(parsed, dict):
        if isinstance(parsed.get("rows"), list) and len(parsed) == 1:
            for idx, item in enumerate(parsed["rows"], start=1):
                if not isinstance(item, dict):
                    raise ValueError(f"'rows' element {idx} must be an object")
            return parsed["rows"]
        return [parsed]
    raise ValueError("Input JSON must be an object, an array of objects, {'rows': [...]}, or JSONL")


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def row_pk(row: dict[str, str], pk_cols: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(cell(row, col) for col in pk_cols)


def upsert_table(
    project: Path,
    *,
    table: str,
    incoming: list[dict[str, object]],
    mode: str = "upsert",
    strict_enums: bool = False,
    ignore_unknown_columns: bool = False,
    dry_run: bool = False,
) -> tuple[int, dict[str, object]]:
    if table not in CSV_SCHEMAS:
        raise ValueError(f"Unsupported table '{table}' (allowed: {sorted(CSV_SCHEMAS)})")
    fields = CSV_SCHEMAS[table]
    field_set = set(fields)
    pk_cols = PRIMARY_KEYS[table]
    enum_map = ENUM_SCHEMAS.get(table, {})

    errors: list[str] = []
    warnings: list[str] = []
    normalized_incoming: list[dict[str, str]] = []

    for idx, raw_row in enumerate(incoming, start=1):
        unknown_cols = sorted(set(raw_row.keys()) - field_set)
        if unknown_cols:
            msg = f"Row {idx} contains unknown columns for {table}: {unknown_cols} (valid: {fields})"
            if ignore_unknown_columns:
                warnings.append(msg)
            else:
                errors.append(msg)
        norm_row: dict[str, str] = {}
        for k, v in raw_row.items():
            if k not in field_set:
                continue
            sval = stringify_value(v)
            norm_row[k] = sval
            if k in enum_map and sval.strip() and sval.strip() not in enum_map[k]:
                emsg = f"Row {idx} has invalid enum {table}.{k}='{sval.strip()}' (allowed: {sorted(enum_map[k])})"
                if strict_enums:
                    errors.append(emsg)
                else:
                    warnings.append(emsg)
        missing_pk = [col for col in pk_cols if not norm_row.get(col, "").strip()]
        if missing_pk:
            errors.append(f"Row {idx} is missing required primary key column(s) {missing_pk} for {table}")
        normalized_incoming.append(norm_row)

    csv_path = project / table
    existing_rows = read_csv_rows(csv_path) if mode != "replace" else []
    # Normalize existing rows to full schema columns
    result_rows: list[dict[str, str]] = [{f: row.get(f, "") for f in fields} for row in existing_rows]
    pk_to_index: dict[tuple[str, ...], int] = {}
    for idx, row in enumerate(result_rows):
        pk = row_pk(row, pk_cols)
        if all(pk):
            pk_to_index[pk] = idx

    inserted = 0
    updated = 0
    unchanged = 0

    if not errors:
        seen_in_payload: set[tuple[str, ...]] = set()
        for idx, patch in enumerate(normalized_incoming, start=1):
            pk = row_pk(patch, pk_cols)
            if mode == "replace" and pk in seen_in_payload:
                errors.append(f"Row {idx} duplicates primary key {pk} inside replace payload")
                continue
            seen_in_payload.add(pk)

            if pk in pk_to_index:
                if mode == "append":
                    errors.append(f"Row {idx} primary key {pk} already exists in {table} (use --mode upsert to update)")
                    continue
                target = result_rows[pk_to_index[pk]]
                changed = False
                for col, new_val in patch.items():
                    if target.get(col, "") != new_val:
                        target[col] = new_val
                        changed = True
                if changed:
                    updated += 1
                else:
                    unchanged += 1
            else:
                new_full = {f: patch.get(f, "") for f in fields}
                pk_to_index[pk] = len(result_rows)
                result_rows.append(new_full)
                inserted += 1

    if not errors and not dry_run:
        write_csv_rows(csv_path, fields, result_rows)

    summary = {
        "project_dir": str(project),
        "table": table,
        "mode": mode,
        "dry_run": dry_run,
        "status": "ok" if not errors else "error",
        "inserted": inserted,
        "updated": updated,
        "unchanged": unchanged,
        "total_rows": len(result_rows),
        "warnings": warnings,
        "errors": errors,
    }
    return (0 if not errors else 1), summary


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument(
        "--table",
        required=True,
        choices=sorted(CSV_SCHEMAS.keys()),
        help="Target v3.0 CSV table filename (e.g. screening.csv, evidence_table.csv)",
    )
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--input", help="Path to a UTF-8 JSON or JSONL file containing row objects")
    src_group.add_argument("--stdin", action="store_true", help="Read JSON or JSONL row objects from stdin")
    parser.add_argument(
        "--mode",
        default="upsert",
        choices=["upsert", "append", "replace"],
        help="Write mode: upsert (partial patch by PK, default), append (error on existing PK), or replace",
    )
    parser.add_argument("--strict-enums", action="store_true", help="Fail if any controlled-vocabulary enum is invalid")
    parser.add_argument(
        "--ignore-unknown-columns",
        action="store_true",
        help="Warn and drop unknown keys instead of failing on schema typos",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate and report diff counts without writing CSV")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    if args.stdin:
        raw_text = sys.stdin.read()
    else:
        in_path = Path(args.input).expanduser().resolve()
        if not in_path.is_file():
            raise SystemExit(f"Input file does not exist: {in_path}")
        raw_text = in_path.read_text(encoding="utf-8-sig")

    try:
        incoming = parse_input_records(raw_text)
    except ValueError as exc:
        print(json.dumps({"status": "error", "errors": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1

    rc, report = upsert_table(
        project,
        table=args.table,
        incoming=incoming,
        mode=args.mode,
        strict_enums=args.strict_enums,
        ignore_unknown_columns=args.ignore_unknown_columns,
        dry_run=args.dry_run,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
