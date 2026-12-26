"""Re-export shim delegating atomic file I/O to vendored evidence_core.atomic_io."""

from __future__ import annotations

import os  # noqa: F401
import sys
import time  # noqa: F401
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_VENDOR_DIR = _SCRIPT_DIR / "_vendor"
for _p in (str(_VENDOR_DIR), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import (  # noqa: E402,F401
    atomic_write_bytes,
    atomic_write_csv,
    atomic_write_json,
    atomic_write_text,
    decode_bytes_with_fallback,
    default_encoding_for_path,
    ensure_script_dir,
    ensure_vendor_path,
    install_loopback_no_proxy,
    parse_csv_bytes,
    read_csv_rows,
    read_text_with_fallback,
    sha256_bytes,
    sha256_file,
)
