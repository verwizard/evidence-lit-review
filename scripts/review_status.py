#!/usr/bin/env python3
"""30-second cold-start project status summary and zero-cost environment doctor for evidence-lit-review."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import install_loopback_no_proxy, read_csv_rows, sha256_file
    from schema import CSV_SCHEMAS, DATAPACKAGE_TEMPLATE_PATH, SCHEMA_VERSION
except ImportError:  # pragma: no cover
    from .atomic_io import install_loopback_no_proxy, read_csv_rows, sha256_file
    from .schema import CSV_SCHEMAS, DATAPACKAGE_TEMPLATE_PATH, SCHEMA_VERSION


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def detect_optional_pdf_engines() -> list[str]:
    found: list[str] = []
    for mod in ("fitz", "pypdf", "PyPDF2", "pdfplumber"):
        try:
            __import__(mod)
            found.append(mod)
        except ImportError:
            continue
    return found


def run_doctor(*, check_network: bool = False, timeout: float = 8.0) -> dict[str, object]:
    install_loopback_no_proxy()
    dp_ok = False
    dp_resources = 0
    if DATAPACKAGE_TEMPLATE_PATH.is_file():
        try:
            dp_obj = json.loads(DATAPACKAGE_TEMPLATE_PATH.read_text(encoding="utf-8"))
            dp_resources = len(dp_obj.get("resources") or [])
            dp_ok = dp_resources == len(CSV_SCHEMAS)
        except (OSError, json.JSONDecodeError):
            dp_ok = False

    env_report: dict[str, object] = {
        "mode": "doctor",
        "status": "ok" if (sys.version_info >= (3, 8) and dp_ok) else "warn",
        "python": {
            "version": platform.python_version(),
            "meets_min_3_8": sys.version_info >= (3, 8),
            "stdout_encoding": getattr(sys.stdout, "encoding", "unknown"),
            "platform": platform.platform(),
        },
        "bundled_contracts": {
            "schema_version": SCHEMA_VERSION,
            "datapackage_template_ok": dp_ok,
            "datapackage_resources": dp_resources,
        },
        "optional_tools": {
            "pdf_engines": detect_optional_pdf_engines(),
            "pandoc": bool(shutil.which("pandoc")),
            "pdflatex": bool(shutil.which("pdflatex")),
            "tectonic": bool(shutil.which("tectonic")),
        },
        "environment": {
            "openalex_api_key_set": bool(os.environ.get("OPENALEX_API_KEY", "").strip()),
            "s2_api_key_set": bool(os.environ.get("S2_API_KEY", "").strip()),
            "no_proxy_has_loopback": "127.0.0.1" in os.environ.get("NO_PROXY", "") and "localhost" in os.environ.get("NO_PROXY", ""),
            "http_proxy_set": bool(os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")),
            "https_proxy_set": bool(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")),
        },
    }

    if check_network:
        probes: dict[str, dict[str, object]] = {}
        endpoints = {
            "openalex": "https://api.openalex.org/works?per-page=1",
            "crossref": "https://api.crossref.org/works?rows=1",
            "arxiv": "https://export.arxiv.org/api/query?search_query=all:transformer&max_results=1",
        }
        headers = {"User-Agent": "evidence-lit-review-doctor/3.3.0"}
        for name, url in endpoints.items():
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    probes[name] = {"reachable": True, "status": getattr(resp, "status", 200)}
            except urllib.error.HTTPError as exc:
                probes[name] = {"reachable": True, "status": exc.code, "note": str(exc.reason)}
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                probes[name] = {"reachable": False, "error": str(exc)}
        env_report["network_probes"] = probes

    return env_report


def _load_report_summary(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return {
                "status": payload.get("status"),
                "summary": payload.get("summary"),
            }
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {"status": "unreadable"}
    return None


def inspect_project_status(project: Path) -> dict[str, object]:
    meta_path = project / "metadata.json"
    metadata: dict[str, object] = {}
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                metadata = loaded
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass

    tables: dict[str, dict[str, object]] = {}
    parsed_tables: dict[str, list[dict[str, str]]] = {}
    for fname in CSV_SCHEMAS:
        fpath = project / fname
        if fpath.is_file():
            rows = read_csv_rows(fpath)
            parsed_tables[fname] = rows
            tables[fname] = {"rows": len(rows), "sha256": sha256_file(fpath)[:16]}
        else:
            parsed_tables[fname] = []
            tables[fname] = {"rows": 0, "missing": True}

    screening = parsed_tables["screening.csv"]
    evidence = parsed_tables["evidence_table.csv"]
    claims = parsed_tables["claim_registry.csv"]
    routes = parsed_tables["evidence_matrix_by_route.csv"]

    keep_ids = [cell(r, "record_id") for r in screening if cell(r, "final_decision") == "keep" and cell(r, "record_id")]
    extracted_ids = {
        cell(r, "record_id")
        for r in evidence
        if cell(r, "record_id") and cell(r, "method") and cell(r, "key_findings")
    }
    unextracted_keep_ids = [rid for rid in keep_ids if rid not in extracted_ids]

    cache_dir = project / "_fulltext_cache"
    cached_working = sum(1 for rid in keep_ids if (cache_dir / f"{rid}.md").is_file())
    cached_lossless = sum(1 for rid in keep_ids if (cache_dir / f"{rid}.full.md").is_file())

    missing_ft_path = project / "missing_fulltext_manifest.csv"
    missing_ft_rows = read_csv_rows(missing_ft_path) if missing_ft_path.is_file() else []

    cit_summary = _load_report_summary(project / "citation_verification_report.json")
    num_summary = _load_report_summary(project / "numeric_grounding_report.json")
    lint_summary = _load_report_summary(project / "review_lint_report.json")

    # Infer current stage and crisp next actions
    next_actions: list[str] = []
    if not screening:
        stage = "1_search_needed"
        next_actions.append("Run scripts/lit_search.py --query / --snowball-from or sync_derived.py --import-bib.")
    elif not keep_ids:
        stage = "2_screening_needed"
        next_actions.append("Complete Pass A/B screening in screening.csv (set final_decision='keep'|'exclude').")
    elif cached_working < len(keep_ids):
        stage = "3_fulltext_fetch_needed"
        next_actions.append("Run scripts/fetch_open_fulltext.py <project_dir> --update-screening-status.")
    elif unextracted_keep_ids:
        stage = "4_extraction_in_progress"
        if len(keep_ids) >= 10:
            next_actions.append("Run scripts/plan_extract_batches.py <project_dir> --plan --unextracted-only.")
        else:
            next_actions.append(f"Extract remaining kept records into evidence_table.csv: {unextracted_keep_ids[:10]}")
    elif not claims or not routes:
        stage = "5_synthesis_and_drafting"
        next_actions.append("Populate evidence_matrix_by_route.csv, claim_registry.csv, comparison/conflict matrices, and review_draft.md.")
    elif not lint_summary or lint_summary.get("status") != "pass":
        stage = "6_verification_and_lint"
        if not num_summary:
            next_actions.append("Run scripts/verify_numeric_grounding.py <project_dir>.")
        if not cit_summary:
            next_actions.append("Run scripts/verify_citations.py <project_dir>.")
        next_actions.append("Run scripts/sync_derived.py <project_dir> --assign-missing-refs.")
        next_actions.append("Run scripts/review_lint.py <project_dir> --blind-audit --strict.")
    else:
        stage = "7_ready"
        next_actions.append("All core gates passed; inspect human_verification_status in metadata.json before final submission.")

    disc = metadata.get("ai_assistance_disclosure") if isinstance(metadata.get("ai_assistance_disclosure"), dict) else {}
    return {
        "mode": "project_status",
        "project_dir": str(project),
        "topic": metadata.get("topic", ""),
        "schema_version": metadata.get("schema_version", ""),
        "datapackage_present": (project / "datapackage.json").is_file(),
        "inferred_stage": stage,
        "counts": {
            "candidates": len(screening),
            "keep": len(keep_ids),
            "exclude": sum(1 for r in screening if cell(r, "final_decision") == "exclude"),
            "extracted_keep": len(keep_ids) - len(unextracted_keep_ids),
            "unextracted_keep": len(unextracted_keep_ids),
            "strong": sum(1 for r in evidence if cell(r, "evidence_strength") == "strong"),
            "partial": sum(1 for r in evidence if cell(r, "evidence_strength") == "partial"),
            "cached_working_cards": cached_working,
            "cached_lossless_archives": cached_lossless,
            "missing_fulltext_manifest_rows": len(missing_ft_rows),
        },
        "unextracted_keep_ids": unextracted_keep_ids[:20],
        "ai_disclosure": {
            "standard": disc.get("standard", ""),
            "model_or_agent": disc.get("model_or_agent", ""),
            "human_verification_status": disc.get("human_verification_status", ""),
        },
        "reports": {
            "citation_verification": cit_summary,
            "numeric_grounding": num_summary,
            "review_lint": lint_summary,
        },
        "tables": tables,
        "next_actions": next_actions,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "project_dir",
        nargs="?",
        default=None,
        help="Path to an evidence-lit-review project directory for 30-second cold-start JSON status",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Run zero-cost environment, Python, optional PDF/LaTeX/Pandoc, and datapackage preflight check",
    )
    parser.add_argument(
        "--check-network",
        action="store_true",
        help="With --doctor, also probe OpenAlex, Crossref, and arXiv reachability",
    )
    parser.add_argument("--timeout", type=float, default=8.0, help="HTTP probe timeout in seconds for --check-network")
    args = parser.parse_args(argv)

    if not args.doctor and not args.project_dir:
        raise SystemExit("Provide a <project_dir> for project status or pass --doctor for environment diagnostics.")

    out: dict[str, object] = {}
    if args.doctor:
        doc = run_doctor(check_network=args.check_network, timeout=args.timeout)
        if not args.project_dir:
            print(json.dumps(doc, ensure_ascii=False, indent=2))
            return 0 if doc["status"] == "ok" else 1
        out["doctor"] = doc

    if args.project_dir:
        project = Path(args.project_dir).expanduser().resolve()
        if not project.is_dir():
            raise SystemExit(f"Project directory does not exist: {project}")
        status = inspect_project_status(project)
        if args.doctor:
            out["project_status"] = status
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
