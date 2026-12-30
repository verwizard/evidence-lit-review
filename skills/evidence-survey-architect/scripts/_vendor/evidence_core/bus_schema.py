"""Shared v3.0 10-table CSV bus schemas, controlled vocabularies, and compatibility helpers."""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .atomic_io import atomic_write_json, read_csv_rows
except ImportError:  # pragma: no cover
    from atomic_io import atomic_write_json, read_csv_rows  # type: ignore

SCHEMA_VERSION = "3.0"
BUS_SCHEMA_COMPAT = ">=3.0,<4.0"
DATAPACKAGE_TEMPLATE_PATH = Path(__file__).resolve().parent / "datapackage_v3.json"

CSV_SCHEMAS = {
    "screening.csv": [
        "record_id", "study_id", "title", "authors", "year", "venue", "document_type",
        "doi", "arxiv_id", "openreview_id", "source_url", "candidate_source", "retrieval_date",
        "version_relation", "pass_a_decision", "pass_a_reason", "pass_b_decision",
        "screening_reason", "full_text_status", "final_decision",
    ],
    "evidence_table.csv": [
        "record_id", "ref_no", "cite_key", "technical_route", "research_question",
        "study_type", "datasets", "method", "comparators", "outcomes", "key_findings",
        "limitations", "review_relevance", "evidence_strength", "evidence_direction",
        "evidence_checked", "evidence_locator", "methodological_quality", "quality_flags",
        "comparison_validity", "citable_claim",
    ],
    "reference_map.csv": [
        "ref_no", "record_id", "study_id", "cite_key", "title", "authors", "year", "venue",
        "doi", "arxiv_id", "openreview_id", "version_relation", "evidence_strength",
        "methodological_quality", "source_url",
    ],
    "claim_registry.csv": [
        "claim_id", "claim_type", "claim", "supporting_refs", "contradicting_refs",
        "boundary_conditions", "confidence", "partial_dependency", "sensitivity_without_partial",
        "evidence_locators", "draft_section",
    ],
    "search_log.csv": [
        "search_id", "search_mode", "search_method", "source", "query_or_seed", "search_date",
        "start_year", "end_year", "filters", "hit_count", "records_exported_or_added",
        "stopping_rule_note", "notes",
    ],
    "comparison_matrix.csv": [
        "comparison_id", "ref_a", "ref_b", "target_outcome", "dataset", "split_or_design",
        "metric", "protocol_or_regime", "extra_data_comparable", "model_scale_comparable",
        "comparison_validity", "reason",
    ],
    "conflict_matrix.csv": [
        "conflict_id", "question", "evidence_for", "evidence_against_or_boundary",
        "comparison_validity", "likely_heterogeneity", "synthesis", "confidence",
    ],
    "evidence_matrix_by_route.csv": [
        "route_id", "technical_route", "included_refs", "shared_technical_idea",
        "synthesized_evidence", "main_metrics", "advantages", "limitations",
        "applicability_boundary", "main_heterogeneity", "confidence",
    ],
    "coverage_audit.csv": [
        "dimension", "value", "n_records", "n_keep", "n_strong", "n_partial", "share_keep", "flag", "notes",
    ],
    "bibliometrics.csv": [
        "record_id", "ref_no", "venue", "venue_type",
        "journal_impact_factor", "impact_factor_year", "impact_factor_source",
        "cas_quartile", "cas_quartile_year", "cas_quartile_source",
        "conference_tier", "conference_tier_source", "citation_count",
        "citation_source", "citation_as_of", "bibliometric_status", "notes",
    ],
}

OPTIONAL_FILES = ("bibliometrics.csv",)
DERIVED_FILES = ("reference_map.csv", "coverage_audit.csv")
REQUIRED_FILES = tuple(name for name in CSV_SCHEMAS if name not in OPTIONAL_FILES) + ("metadata.json", "review_draft.md")

HUMAN_VERIFICATION_STATUSES = {"pending", "spot_checked", "fully_verified"}

ENUM_SCHEMAS: dict[str, dict[str, set[str]]] = {
    "screening.csv": {
        "pass_a_decision": {"keep", "exclude"},
        "pass_b_decision": {"keep", "exclude", "not_applicable"},
        "final_decision": {"keep", "exclude"},
        "full_text_status": {
            "full_text",
            "partial_text",
            "abstract_only",
            "metadata_only",
            "not_checked",
        },
        "version_relation": {
            "independent",
            "primary_version",
            "preprint_of_published",
            "conference_precursor",
            "extended_journal_version",
            "duplicate",
        },
    },
    "evidence_table.csv": {
        "evidence_strength": {"strong", "partial"},
        "methodological_quality": {"high", "moderate", "low", "unclear"},
        "evidence_direction": {"supportive", "mixed", "contradictory", "inconclusive", "neutral"},
        "comparison_validity": {"comparable", "partially_comparable", "not_comparable"},
    },
    "reference_map.csv": {
        "evidence_strength": {"strong", "partial"},
        "methodological_quality": {"high", "moderate", "low", "unclear"},
    },
    "claim_registry.csv": {
        "claim_type": {
            "route",
            "comparison",
            "conflict",
            "boundary",
            "limitation",
            "coverage",
            "safety",
            "methodological",
            "other",
        },
        "confidence": {"high", "moderate", "low"},
        "partial_dependency": {"none", "low", "medium", "high"},
    },
    "search_log.csv": {
        "search_mode": {"targeted", "systematic"},
        "search_method": {
            "keyword_search",
            "backward_snowball",
            "forward_snowball",
            "co_citation",
            "seed_import",
            "manual_seed",
        },
    },
    "comparison_matrix.csv": {
        "extra_data_comparable": {"yes", "no", "partially", "unclear", "not_applicable"},
        "model_scale_comparable": {"yes", "no", "partially", "unclear", "not_applicable"},
        "comparison_validity": {"comparable", "partially_comparable", "not_comparable"},
    },
    "conflict_matrix.csv": {
        "comparison_validity": {"comparable", "partially_comparable", "not_comparable"},
        "confidence": {"high", "moderate", "low"},
    },
    "evidence_matrix_by_route.csv": {
        "confidence": {"high", "moderate", "low"},
    },
    "bibliometrics.csv": {
        "venue_type": {
            "journal",
            "conference",
            "workshop",
            "conference/workshop",
            "book_chapter",
            "preprint",
            "other",
        },
        "bibliometric_status": {"verified", "partial", "not_verified", "not_applicable"},
    },
}

ARXIV_ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", re.IGNORECASE)
ARXIV_EXTRACT_RE = re.compile(
    r"(?:10\.48550/arxiv\.|arxiv\.org/(?:abs|pdf)/|^arxiv:)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.IGNORECASE,
)
OPENREVIEW_EXTRACT_RE = re.compile(r"openreview\.net/(?:forum|pdf)\?id=([A-Za-z0-9_\-]+)", re.IGNORECASE)
OPENREVIEW_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{5,40}$")
CSTR_EXTRACT_RE = re.compile(
    r"(?:https?://(?:www\.)?cstr\.cn/(?:detail\?identifier=)?|cstr:)(\d{5}\.\d{2}\.[A-Za-z0-9._\-/]+)",
    re.IGNORECASE,
)
CSTR_ID_RE = re.compile(r"^(?:cstr:)?(\d{5}\.\d{2}\.[A-Za-z0-9._\-/]+)$", re.IGNORECASE)

CCF_CATALOG_SOURCE = "CCF Recommended International Academic Conferences and Periodicals Catalog"

NON_MAIN_TRACK_VENUE_RE = re.compile(
    r"\bfindings\s+of\b|\bextended\s+abstracts?\b|\bcompanion\b|\bdemo(?:nstration)?s?\b"
    r"|\bposter\s+track\b|\bdoctoral\s+consortium\b|\btutorials?\b",
    re.IGNORECASE,
)

CCF_CONFERENCE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CCF-A", re.compile(r"\b(?:CVPR|ICCV|NeurIPS|NIPS|ICML|AAAI|IJCAI|ACL|KDD|SIGKDD|SIGIR|WWW|TheWebConf|OSDI|SOSP|USENIX\s+ATC|USENIX\s+FAST|ASPLOS|ISCA|MICRO|HPCA|SIGCOMM|MobiCom|INFOCOM|CCS|NDSS|USENIX\s+Security|ICSE|FSE|ESEC/FSE|ASE|ISSTA|PLDI|POPL|OOPSLA|SIGMOD|VLDB|ICDE|STOC|FOCS|SODA|IEEE\s+VR|ACM\s+MM)\b", re.IGNORECASE)),
    ("CCF-A", re.compile(r"international\s+conference\s+on\s+machine\s+learning|neural\s+information\s+processing\s+systems|computer\s+vision\s+and\s+pattern\s+recognition|international\s+conference\s+on\s+computer\s+vision|association\s+for\s+computational\s+linguistics|international\s+joint\s+conference\s+on\s+artificial\s+intelligence|aaai\s+conference\s+on\s+artificial\s+intelligence|conference\s+on\s+file\s+and\s+storage\s+technologies|ieee\s+conference\s+on\s+virtual\s+reality", re.IGNORECASE)),
    ("CCF-B", re.compile(r"\b(?:ECCV|EMNLP|NAACL|COLING|ICRA|IROS|ICASSP|INTERSPEECH|ICME|ICDM|SDM|CIKM|WSDM|RecSys|ECAI|UAI|COLT|AISTATS|CoRL|RSS|MICCAI|BIBM|EuroSys|ICDCS|CoNEXT|IMC|ACSAC|RAID|DSN|ISSRE|SANER|ICPC|CAiSE|EDBT|DASFAA)\b", re.IGNORECASE)),
    ("CCF-B", re.compile(r"european\s+conference\s+on\s+computer\s+vision|empirical\s+methods\s+in\s+natural\s+language\s+processing|robotics\s+and\s+automation|intelligent\s+robots\s+and\s+systems|international\s+conference\s+on\s+multimedia\s+and\s+expo|conference\s+on\s+robot\s+learning|robotics:\s*science\s+and\s+systems", re.IGNORECASE)),
    ("CCF-C", re.compile(r"\b(?:WACV|BMVC|ACCV|ICPR|ICIP|IJCNN|ICONIP|PRICAI|CoNLL|AACL|EACL|PAKDD|PKDD|ECML|ICANN|FG|IJCB)\b", re.IGNORECASE)),
)


def match_ccf_conference_tier(venue: str, venue_type: str = "") -> tuple[str, str]:
    """Return (ccf_tier, catalog_source) for recognized non-workshop main-track CS/AI conferences."""
    v = (venue or "").strip()
    vt = (venue_type or "").strip().lower()
    if not v:
        return "", ""
    if "workshop" in v.lower() or "workshop" in vt or re.search(r"\b[A-Z]+W\b", v):
        return "", ""
    if NON_MAIN_TRACK_VENUE_RE.search(v):
        return "", ""
    if vt in {"journal", "preprint", "book_chapter"}:
        return "", ""
    for tier, pattern in CCF_CONFERENCE_RULES:
        if pattern.search(v):
            return tier, CCF_CATALOG_SOURCE
    return "", ""


def extract_arxiv_and_openreview(doi: str, url: str, existing_arxiv: str = "", existing_or: str = "") -> tuple[str, str]:
    """Extract canonical arxiv_id and openreview_id from DOI/URL fields when not already set."""
    arxiv_id = (existing_arxiv or "").strip()
    openreview_id = (existing_or or "").strip()
    if not arxiv_id:
        for text in (doi or "", url or ""):
            m = ARXIV_EXTRACT_RE.search(text)
            if m:
                arxiv_id = re.sub(r"\.pdf$", "", m.group(1), flags=re.IGNORECASE)
                break
    if not openreview_id and url:
        m = OPENREVIEW_EXTRACT_RE.search(url)
        if m:
            openreview_id = m.group(1)
    return arxiv_id, openreview_id


def fold_doi(doi: str) -> str:
    """Strip doi.org URL prefixes and perform strict ASCII-only case folding."""
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip(), flags=re.IGNORECASE).strip()
    return "".join(ch.lower() if "A" <= ch <= "Z" else ch for ch in cleaned)


def extract_cstr_id(doi: str, url: str = "") -> str:
    """Extract canonical CSTR PID (without prefix) from doi or source_url without adding CSV columns."""
    for text in (doi or "", url or ""):
        raw = text.strip()
        if not raw:
            continue
        m = CSTR_EXTRACT_RE.search(raw)
        if m:
            return m.group(1).rstrip(".,;)")
        if raw.lower().startswith("cstr:"):
            m2 = CSTR_ID_RE.match(raw)
            if m2:
                return m2.group(1).rstrip(".,;)")
    return ""


def write_project_datapackage(project: Path, *, caller: str = "") -> Path:
    """Emit self-contained Frictionless datapackage.json into the project directory."""
    target = project / "datapackage.json"
    if DATAPACKAGE_TEMPLATE_PATH.is_file():
        payload = json.loads(DATAPACKAGE_TEMPLATE_PATH.read_text(encoding="utf-8"))
        atomic_write_json(target, payload, project_dir=project, caller=caller or "bus_schema.py")
    return target


def verify_bus_compatibility(project_dir: Path) -> tuple[bool, list[str]]:
    """Read-only verification that an upstream v3.x review directory is valid and complete for downstream skills."""
    errors: list[str] = []
    if not project_dir.is_dir():
        return False, [f"Project directory does not exist: {project_dir}"]

    meta_path = project_dir / "metadata.json"
    if not meta_path.is_file():
        errors.append("Missing required upstream file: metadata.json")
    else:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            sv = str(meta.get("schema_version") or "").strip()
            if not sv.startswith("3."):
                errors.append(
                    f"Incompatible upstream metadata.json schema_version='{sv}' "
                    f"(expected {BUS_SCHEMA_COMPAT}; run migrate_v2_to_v3.py first)"
                )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"Cannot parse metadata.json: {exc}")

    dp_path = project_dir / "datapackage.json"
    if dp_path.is_file():
        try:
            dp = json.loads(dp_path.read_text(encoding="utf-8"))
            bsv = str(dp.get("bus_schema_version") or "3.0").strip()
            if not bsv.startswith("3."):
                errors.append(f"Incompatible datapackage.json bus_schema_version='{bsv}' (expected {BUS_SCHEMA_COMPAT})")
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"Cannot parse datapackage.json: {exc}")

    for req_name in REQUIRED_FILES:
        if not (project_dir / req_name).is_file():
            errors.append(f"Missing required upstream bus file: {req_name}")

    for table_name, expected_cols in CSV_SCHEMAS.items():
        t_path = project_dir / table_name
        if not t_path.is_file():
            continue
        rows = read_csv_rows(t_path)
        if rows:
            missing_cols = [c for c in expected_cols if c not in rows[0]]
            if missing_cols:
                errors.append(f"Upstream {table_name} missing required columns: {missing_cols}")

    lint_report_path = project_dir / "review_lint_report.json"
    if lint_report_path.is_file():
        try:
            lint_rep = json.loads(lint_report_path.read_text(encoding="utf-8"))
            lint_errs = int((lint_rep.get("summary") or {}).get("errors") or 0)
            if lint_errs > 0 or lint_rep.get("status") == "fail":
                errors.append(f"Upstream review_lint_report.json reports failure (errors={lint_errs}); fix upstream review first")
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"Cannot parse review_lint_report.json: {exc}")

    return len(errors) == 0, errors


def default_ai_disclosure(model_or_agent: str = "", initial_tool: str = "") -> dict[str, object]:
    tools = [initial_tool] if initial_tool else []
    return {
        "standard": "Cochrane RAISE 2026 / PRISMA-AI",
        "model_or_agent": model_or_agent,
        "disclosure_date": date.today().isoformat(),
        "assisted_stages": ["search", "screening", "extraction", "synthesis", "drafting"],
        "scope": "literature search, two-stage screening, structured extraction, synthesis drafting, and deterministic verification",
        "verification_tools_run": tools,
        "human_verification_status": "pending",
        "retention_policy": "Retain search_log.csv, verification reports, and prompts/outputs for >=5 years.",
        "disclosure_note": (
            "AI-assisted evidence synthesis aligned with Cochrane RAISE 2026 and emerging PRISMA-AI guidance; "
            "human researcher retains final accountability for study eligibility, full-text verification, and synthesis claims."
        ),
    }


def record_verification_tool(metadata_path: Path, tool_name: str) -> None:
    """Idempotently record a deterministic CLI tool execution in a JSON metadata file."""
    if not metadata_path.is_file():
        return
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            return
        disc = metadata.get("ai_assistance_disclosure")
        if not isinstance(disc, dict):
            disc = default_ai_disclosure()
            metadata["ai_assistance_disclosure"] = disc
        tools = disc.get("verification_tools_run")
        if not isinstance(tools, list):
            tools = []
        if tool_name not in tools:
            tools.append(tool_name)
            disc["verification_tools_run"] = tools
            atomic_write_json(
                metadata_path,
                metadata,
                project_dir=metadata_path.parent,
                caller=tool_name,
            )
    except (OSError, UnicodeError, json.JSONDecodeError):
        return
