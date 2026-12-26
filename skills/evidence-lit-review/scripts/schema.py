"""Re-export shim delegating v3.0 10-table bus schemas to vendored evidence_core.bus_schema."""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_VENDOR_DIR = _SCRIPT_DIR / "_vendor"
for _p in (str(_VENDOR_DIR), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.bus_schema import (  # noqa: E402,F401
    ARXIV_EXTRACT_RE,
    ARXIV_ID_RE,
    BUS_SCHEMA_COMPAT,
    CCF_CATALOG_SOURCE,
    CCF_CONFERENCE_RULES,
    CSTR_EXTRACT_RE,
    CSTR_ID_RE,
    CSV_SCHEMAS,
    DATAPACKAGE_TEMPLATE_PATH,
    DERIVED_FILES,
    ENUM_SCHEMAS,
    HUMAN_VERIFICATION_STATUSES,
    NON_MAIN_TRACK_VENUE_RE,
    OPENREVIEW_EXTRACT_RE,
    OPENREVIEW_ID_RE,
    OPTIONAL_FILES,
    REQUIRED_FILES,
    SCHEMA_VERSION,
    default_ai_disclosure,
    extract_arxiv_and_openreview,
    extract_cstr_id,
    fold_doi,
    match_ccf_conference_tier,
    record_verification_tool,
    verify_bus_compatibility,
    write_project_datapackage,
)
