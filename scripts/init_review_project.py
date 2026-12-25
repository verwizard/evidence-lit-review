#!/usr/bin/env python3
"""Create a blank, schema-stable evidence-lit-review v3.0 project."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_csv, atomic_write_json, atomic_write_text
    from schema import CSV_SCHEMAS, SCHEMA_VERSION, default_ai_disclosure, write_project_datapackage
except ImportError:  # pragma: no cover - supports python -m scripts.init_review_project
    from .atomic_io import atomic_write_csv, atomic_write_json, atomic_write_text
    from .schema import CSV_SCHEMAS, SCHEMA_VERSION, default_ai_disclosure, write_project_datapackage

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

DRAFT_TEMPLATES = {
    "zh": (
        "# {topic}：{subtitle}\n\n"
        "## 摘要\n\n"
        "## 1. 综述范围与研究问题\n\n"
        "## 2. 方法与证据边界\n\n"
        "### 2.1 AI 辅助与人工复核声明\n\n"
        "## 3. 纳入证据概况\n\n"
        "## 4. 技术路线综合\n\n"
        "## 5. 冲突、异质性与适用边界\n\n"
        "## 6. 结论\n\n"
        "## 参考文献\n"
    ),
    "en": (
        "# {topic}: {subtitle}\n\n"
        "## Abstract\n\n"
        "## 1. Scope and Research Questions\n\n"
        "## 2. Methods and Evidence Boundaries\n\n"
        "### 2.1 AI Assistance and Human Verification Disclosure\n\n"
        "## 3. Overview of Included Evidence\n\n"
        "## 4. Technical Route Synthesis\n\n"
        "## 5. Conflicts, Heterogeneity, and Applicability Boundaries\n\n"
        "## 6. Conclusion\n\n"
        "## References\n"
    ),
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New project directory")
    parser.add_argument("--topic", required=True, help="Review topic")
    parser.add_argument("--start-year", type=int, required=True)
    parser.add_argument("--end-year", type=int, required=True)
    parser.add_argument("--cutoff-date", default=date.today().isoformat())
    parser.add_argument("--search-mode", default="targeted", choices=["targeted", "systematic"])
    parser.add_argument(
        "--lang",
        default="auto",
        choices=["auto", "zh", "en"],
        help="Draft heading language; defaults to auto-detecting from --topic",
    )
    parser.add_argument("--review-type", default=None, help="Optional custom review_type label")
    parser.add_argument(
        "--ai-model",
        default="",
        help="Optional AI model or agent identifier for Cochrane RAISE 2026 / PRISMA-AI disclosure",
    )
    return parser.parse_args(argv)


def write_csv(path: Path, fields: list[str], *, project_dir: Path | None = None) -> None:
    atomic_write_csv(path, fields, [], project_dir=project_dir, caller="init_review_project.py")


def resolve_lang(lang_arg: str, topic: str) -> str:
    if lang_arg in {"zh", "en"}:
        return lang_arg
    return "zh" if CJK_RE.search(topic) else "en"


def build_draft(topic: str, search_mode: str, lang: str) -> str:
    if lang == "zh":
        subtitle = "结构化系统综述" if search_mode == "systematic" else "定向证据综述"
    else:
        subtitle = "Protocol-Backed Systematic Review" if search_mode == "systematic" else "Targeted Evidence Review"
    return DRAFT_TEMPLATES[lang].format(topic=topic, subtitle=subtitle)


def build_metadata(args: argparse.Namespace) -> dict:
    review_type = args.review_type or (
        "protocol-backed systematic review" if args.search_mode == "systematic" else "targeted evidence review"
    )
    notes = [
        "Complete criteria, provenance, and counts as the review progresses.",
        "Bibliometric indicators are contextual annotations with source and date, not hard inclusion gates.",
    ]
    if args.search_mode == "systematic":
        notes.append("Systematic mode requires a user-supplied reproducible search protocol and complete export records.")
    return {
        "schema_version": SCHEMA_VERSION,
        "name": Path(args.output).name,
        "topic": args.topic,
        "start_year": args.start_year,
        "end_year": args.end_year,
        "cutoff_date": args.cutoff_date,
        "final_year_complete": True,
        "review_type": review_type,
        "search_mode": args.search_mode,
        "document_types": ["journal paper", "conference paper"],
        "inclusion_criteria": [],
        "exclusion_criteria": [],
        "candidate_set_provenance": "",
        "search_stopping_rule": "",
        "candidate_count": 0,
        "keep_count": 0,
        "exclude_count": 0,
        "strong_count": 0,
        "partial_count": 0,
        "ai_assistance_disclosure": default_ai_disclosure(
            model_or_agent=(args.ai_model or "").strip(),
            initial_tool="init_review_project.py",
        ),
        "notes": notes,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    if args.start_year > args.end_year:
        raise SystemExit("--start-year must be <= --end-year")
    try:
        cutoff = date.fromisoformat(args.cutoff_date)
    except ValueError as exc:
        raise SystemExit(f"Invalid --cutoff-date: {exc}") from exc

    project = Path(args.output).expanduser().resolve()
    if project.exists() and any(project.iterdir()):
        raise SystemExit(f"Refusing to overwrite a non-empty directory: {project}")
    project.mkdir(parents=True, exist_ok=True)

    metadata = build_metadata(args)
    metadata["final_year_complete"] = cutoff.year > args.end_year or (
        cutoff.year == end_year_val
        and cutoff.month == 12
        and cutoff.day == 31
        if (end_year_val := args.end_year) is not None
        else False
    )
    atomic_write_json(project / "metadata.json", metadata, project_dir=project, caller="init_review_project.py")
    for filename, fields in CSV_SCHEMAS.items():
        write_csv(project / filename, fields, project_dir=project)
    write_project_datapackage(project, caller="init_review_project.py")

    lang = resolve_lang(args.lang, args.topic)
    draft = build_draft(args.topic, args.search_mode, lang)
    atomic_write_text(project / "review_draft.md", draft, encoding="utf-8", project_dir=project, caller="init_review_project.py")
    print(f"Created evidence-lit-review project: {project}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
