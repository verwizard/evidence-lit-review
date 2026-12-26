"""Stdlib-only encoding-aware atomic file I/O, GB18030 fallback decoding, and audit journal helpers."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence


def ensure_script_dir(file_path: str) -> None:
    """Ensure the script's parent directory and its _vendor folder are on sys.path for `python -I`."""
    script_parent = Path(file_path).resolve().parent
    vendor_dir = script_parent / "_vendor"
    for candidate in (str(vendor_dir), str(script_parent)):
        if Path(candidate).is_dir() and candidate not in sys.path:
            sys.path.insert(0, candidate)


def ensure_vendor_path(file_path: str) -> None:
    """Alias of ensure_script_dir for downstream skill scripts using vendored evidence_core."""
    ensure_script_dir(file_path)


def install_loopback_no_proxy() -> None:
    """Ensure localhost and 127.0.0.1 bypass system/campus HTTP proxies."""
    required = ("localhost", "127.0.0.1", "::1")
    for env_key in ("NO_PROXY", "no_proxy"):
        existing = [tok.strip() for tok in os.environ.get(env_key, "").split(",") if tok.strip()]
        existing_lower = {tok.lower() for tok in existing}
        changed = False
        for host in required:
            if host not in existing_lower:
                existing.append(host)
                existing_lower.add(host)
                changed = True
        if changed or env_key not in os.environ:
            os.environ[env_key] = ",".join(existing)


def read_text_with_fallback(path: Path) -> str:
    """Decode text trying utf-8-sig -> utf-8 -> gb18030 (CNKI/Windows compatibility)."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def decode_bytes_with_fallback(raw: bytes) -> str:
    """Decode raw in-memory bytes trying utf-8-sig -> utf-8 -> gb18030."""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    """Read CSV rows using encoding fallback (utf-8-sig -> utf-8 -> gb18030)."""
    if not path.exists():
        return []
    text = read_text_with_fallback(path)
    return list(csv.DictReader(io.StringIO(text, newline="")))


def parse_csv_bytes(raw: bytes) -> list[dict[str, str]]:
    """Parse CSV rows directly from verified in-memory bytes (zero-TOCTOU)."""
    text = decode_bytes_with_fallback(raw)
    return list(csv.DictReader(io.StringIO(text, newline="")))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def default_encoding_for_path(path: Path) -> str:
    """Preserve utf-8-sig BOM on CSV files for Windows Excel CJK compatibility; utf-8 elsewhere."""
    return "utf-8-sig" if path.suffix.lower() == ".csv" else "utf-8"


def _append_journal_entry(
    project_dir: Path,
    *,
    target_path: Path,
    digest: str,
    byte_size: int,
    caller: str,
) -> None:
    try:
        state_dir = project_dir / ".evidence_state"
        state_dir.mkdir(parents=True, exist_ok=True)
        journal_path = state_dir / "journal.jsonl"
        try:
            rel_str = str(target_path.resolve().relative_to(project_dir.resolve())).replace("\\", "/")
        except ValueError:
            rel_str = target_path.name
        entry = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "file": rel_str,
            "sha256": digest,
            "bytes": byte_size,
            "caller": caller or "unknown",
        }
        with journal_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        return


def atomic_write_bytes(
    path: Path,
    data: bytes,
    *,
    project_dir: Path | None = None,
    caller: str = "",
    max_replace_retries: int = 5,
    retry_base_sec: float = 0.05,
) -> str:
    """4-stage durable write: same-dir tmp + flush/fsync + SHA-256 readback + Windows-safe os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    expected_digest = sha256_bytes(data)
    tmp_name = f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    tmp_path = path.parent / tmp_name

    try:
        with tmp_path.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

        actual_digest = sha256_file(tmp_path)
        if actual_digest != expected_digest:
            raise IOError(
                f"Atomic write readback SHA-256 mismatch for {path}: "
                f"expected {expected_digest[:12]}, got {actual_digest[:12]}"
            )

        last_perm_err: PermissionError | None = None
        for attempt in range(max_replace_retries):
            try:
                os.replace(tmp_path, path)
                last_perm_err = None
                break
            except PermissionError as exc:
                last_perm_err = exc
                if attempt + 1 < max_replace_retries:
                    time.sleep(retry_base_sec * (2**attempt))

        if last_perm_err is not None:
            raise PermissionError(
                f"Cannot atomically replace locked file '{path}' after {max_replace_retries} attempts "
                f"({last_perm_err}). Close Excel/WPS or any process holding this file and retry."
            ) from last_perm_err
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    if project_dir is not None:
        _append_journal_entry(
            project_dir,
            target_path=path,
            digest=expected_digest,
            byte_size=len(data),
            caller=caller,
        )
    return expected_digest


def atomic_write_text(
    path: Path,
    text: str,
    *,
    encoding: str | None = None,
    project_dir: Path | None = None,
    caller: str = "",
) -> str:
    enc = encoding or default_encoding_for_path(path)
    return atomic_write_bytes(
        path,
        text.encode(enc),
        project_dir=project_dir,
        caller=caller,
    )


def atomic_write_json(
    path: Path,
    payload: object,
    *,
    project_dir: Path | None = None,
    caller: str = "",
) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    return atomic_write_text(
        path,
        text,
        encoding="utf-8",
        project_dir=project_dir,
        caller=caller,
    )


def atomic_write_csv(
    path: Path,
    fieldnames: Sequence[str],
    rows: Iterable[Mapping[str, object]],
    *,
    project_dir: Path | None = None,
    caller: str = "",
) -> str:
    """Atomically write a UTF-8-BOM CSV (Windows Excel safe)."""
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(fieldnames), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in fieldnames})
    return atomic_write_text(
        path,
        buf.getvalue(),
        encoding="utf-8-sig",
        project_dir=project_dir,
        caller=caller,
    )
