"""Dual-mode cross-turn cooldown + human confirm-phrase/constraint SHA-256 HITL gate lock (zero-TOCTOU)."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .atomic_io import (
        atomic_write_json,
        decode_bytes_with_fallback,
        parse_csv_bytes,
        sha256_bytes,
    )
    from .bus_schema import CSV_SCHEMAS
except ImportError:  # pragma: no cover
    from atomic_io import (  # type: ignore
        atomic_write_json,
        decode_bytes_with_fallback,
        parse_csv_bytes,
        sha256_bytes,
    )
    from bus_schema import CSV_SCHEMAS  # type: ignore

DEFAULT_COOLDOWN_SEC = 15.0
FORBIDDEN_STUB_PHRASES = {
    "", "ok", "okay", "yes", "y", "approve", "approved", "confirm", "confirmed",
    "pass", "go", "proceed", "auto", "agent", "default", "none", "null", "n/a",
    "tbd", "todo", "test", "1234", "123456", "password", "phrase", "待补充", "待核实", "同意", "确认",
}
TEMPLATE_NOTE_RE = re.compile(
    r"^\s*(?:tbd|todo|n/?a|none|pending|insert\s+here|fill\s+in|<[^>]+>|待补充|待核实|请填写)\s*$",
    re.IGNORECASE,
)


class GateError(RuntimeError):
    """Raised when a HITL state lock fails preparation, cooldown, authorization, or SHA-256 integrity."""

    def __init__(self, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class VerifiedBusSnapshot:
    """Zero-TOCTOU in-memory snapshot of cryptographically verified upstream and stage artifacts."""

    project_dir: Path
    gate_id: str
    approval_path: Path
    approval: dict[str, object]
    raw_bytes_by_rel: dict[str, bytes]
    sha256_by_rel: dict[str, str]

    def has_file(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/")
        return norm in self.raw_bytes_by_rel

    def read_text(self, rel_path: str) -> str:
        norm = rel_path.replace("\\", "/")
        if norm not in self.raw_bytes_by_rel:
            raise KeyError(f"Artifact '{norm}' is not bound in verified gate '{self.gate_id}'")
        return decode_bytes_with_fallback(self.raw_bytes_by_rel[norm])

    def read_json(self, rel_path: str) -> dict[str, object]:
        payload = json.loads(self.read_text(rel_path))
        if not isinstance(payload, dict):
            raise ValueError(f"Expected JSON object in '{rel_path}'")
        return payload

    def read_json_any(self, rel_path: str) -> object:
        return json.loads(self.read_text(rel_path))

    def read_csv(self, rel_path: str) -> list[dict[str, str]]:
        norm = rel_path.replace("\\", "/")
        if norm not in self.raw_bytes_by_rel:
            raise KeyError(f"CSV '{norm}' is not bound in verified gate '{self.gate_id}'")
        return parse_csv_bytes(self.raw_bytes_by_rel[norm])


def collect_upstream_bus_rel_paths(project_dir: Path) -> list[str]:
    """Return canonical POSIX relative paths for all existing upstream v3.0 bus files."""
    rels: list[str] = []
    for name in ("metadata.json", "datapackage.json"):
        if (project_dir / name).is_file():
            rels.append(name)
    for csv_name in CSV_SCHEMAS:
        if (project_dir / csv_name).is_file():
            rels.append(csv_name)
    return rels


def _prep_state_path(project_dir: Path, gate_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", gate_id.strip())
    return project_dir / ".evidence_state" / f"gate_prep_{safe_id}.json"


def _snapshot_files(project_dir: Path, rel_paths: Sequence[str]) -> dict[str, dict[str, object]]:
    bound: dict[str, dict[str, object]] = {}
    for rel in rel_paths:
        norm = rel.replace("\\", "/").lstrip("/")
        full = (project_dir / norm).resolve()
        if not full.is_file():
            raise GateError(f"Cannot bind missing required artifact '{norm}' for gate lock", exit_code=2)
        raw = full.read_bytes()
        bound[norm] = {
            "sha256": sha256_bytes(raw),
            "bytes": len(raw),
        }
    return bound


def prepare_gate(
    project_dir: Path,
    *,
    gate_id: str,
    candidate_ids: Sequence[str],
    stage_rel_paths: Sequence[str],
    review_doc_rel_path: str = "",
) -> dict[str, object]:
    """Record gate preparation timestamp and artifact hashes without printing any secret short code."""
    if not candidate_ids:
        raise GateError(f"Gate '{gate_id}' requires at least one selectable candidate_id", exit_code=2)

    all_rels = list(dict.fromkeys([*collect_upstream_bus_rel_paths(project_dir), *stage_rel_paths]))
    bound = _snapshot_files(project_dir, all_rels)
    now_epoch = time.time()
    now_iso = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    payload: dict[str, object] = {
        "gate_id": gate_id,
        "status": "prepared_awaiting_human",
        "prepared_at": now_iso,
        "prepared_at_epoch": round(now_epoch, 3),
        "candidate_ids": list(candidate_ids),
        "review_doc": review_doc_rel_path.replace("\\", "/"),
        "bound_artifacts": bound,
    }
    prep_path = _prep_state_path(project_dir, gate_id)
    atomic_write_json(prep_path, payload, project_dir=project_dir, caller=f"gate_lock.prepare:{gate_id}")
    return payload


def _validate_phrase_and_constraints(
    *,
    confirm_phrase: str,
    gpus: str,
    max_days: int,
    human_note: str,
    strict_tty: bool,
) -> str:
    env_strict = os.environ.get("EVIDENCE_STRICT_TTY_GATE", "").strip() == "1"
    require_tty = bool(strict_tty or env_strict)
    is_real_tty = bool(sys.stdin.isatty() and sys.stdout.isatty())

    if require_tty and not is_real_tty:
        raise GateError(
            "Strict TTY gate mode is enabled (--strict-tty / EVIDENCE_STRICT_TTY_GATE=1), "
            "but stdin/stdout is not an interactive terminal. Run `gate.py --action approve` directly in your terminal.",
            exit_code=2,
        )

    channel = "tty_direct" if (require_tty and is_real_tty) else "agent_relayed"

    gpus_clean = (gpus or "").strip()
    if not gpus_clean or gpus_clean.lower() in FORBIDDEN_STUB_PHRASES or TEMPLATE_NOTE_RE.match(gpus_clean):
        raise GateError("Approval requires a concrete hardware budget (--gpus, e.g. '1xRTX4060Ti-16GB')", exit_code=2)
    if not isinstance(max_days, int) or max_days <= 0 or max_days > 1825:
        raise GateError("Approval requires a realistic positive --max-days schedule bound (1..1825)", exit_code=2)

    note_clean = re.sub(r"\s+", " ", (human_note or "").strip())
    if len(note_clean) < 15 or TEMPLATE_NOTE_RE.match(note_clean):
        raise GateError(
            "Approval requires a non-template --human-note (>= 15 chars) recording researcher rationale or execution bounds",
            exit_code=2,
        )

    phrase_clean = (confirm_phrase or "").strip()
    if channel == "agent_relayed":
        if len(phrase_clean) < 4 or phrase_clean.lower() in FORBIDDEN_STUB_PHRASES:
            raise GateError(
                "Relayed approval requires a researcher-chosen --confirm-phrase (>= 4 chars, non-generic; "
                "generic words like 'ok', 'yes', 'approve', 'confirm' are blocked).",
                exit_code=2,
            )
    return channel


def approve_gate(
    project_dir: Path,
    *,
    gate_id: str,
    approval_path: Path,
    choice: str,
    confirm_phrase: str = "",
    gpus: str = "",
    max_days: int = 0,
    human_note: str = "",
    reviewer: str = "human_researcher",
    strict_tty: bool = False,
    cooldown_sec: float = DEFAULT_COOLDOWN_SEC,
) -> dict[str, object]:
    """Enforce >=15s cross-turn cooldown, phrase/constraint validation, zero-drift check, and write approval.json."""
    prep_path = _prep_state_path(project_dir, gate_id)
    if not prep_path.is_file():
        raise GateError(
            f"Gate '{gate_id}' has not been prepared yet. Run `--action prepare --gate {gate_id}` first and pause for human review.",
            exit_code=2,
        )

    try:
        prep = json.loads(prep_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GateError(f"Corrupt gate preparation state '{prep_path}': {exc}", exit_code=2) from exc

    prep_epoch = float(prep.get("prepared_at_epoch") or 0.0)
    now_epoch = time.time()
    elapsed = now_epoch - prep_epoch
    eff_cooldown = max(1.0, float(cooldown_sec))
    if elapsed < eff_cooldown:
        raise GateError(
            f"Cross-turn cooldown lock active for '{gate_id}': only {elapsed:.1f}s elapsed since prepare "
            f"(minimum {eff_cooldown:.1f}s required). Same-turn automated self-approval is forbidden.",
            exit_code=2,
        )

    allowed_choices = [str(c) for c in (prep.get("candidate_ids") or [])]
    choice_clean = (choice or "").strip()
    if choice_clean not in allowed_choices:
        raise GateError(
            f"Invalid --choice '{choice_clean}' for gate '{gate_id}' (allowed: {allowed_choices})",
            exit_code=2,
        )

    channel = _validate_phrase_and_constraints(
        confirm_phrase=confirm_phrase,
        gpus=gpus,
        max_days=max_days,
        human_note=human_note,
        strict_tty=strict_tty,
    )

    prep_bound = prep.get("bound_artifacts")
    if not isinstance(prep_bound, dict) or not prep_bound:
        raise GateError(f"Gate '{gate_id}' preparation state has empty bound_artifacts", exit_code=2)

    current_bound = _snapshot_files(project_dir, list(prep_bound.keys()))
    drifted: list[str] = []
    for rel, expected_meta in prep_bound.items():
        exp_sha = str((expected_meta or {}).get("sha256") or "")
        cur_sha = str(current_bound.get(rel, {}).get("sha256") or "")
        if not exp_sha or exp_sha != cur_sha:
            drifted.append(rel)
    if drifted:
        raise GateError(
            f"Artifacts drifted after `prepare` for gate '{gate_id}': {drifted}. "
            "Re-run `--action prepare` and present the updated summary to the researcher.",
            exit_code=2,
        )

    phrase_bytes = (confirm_phrase or "").strip().encode("utf-8")
    phrase_digest = sha256_bytes(phrase_bytes) if phrase_bytes else ""
    now_iso = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    approval_payload: dict[str, object] = {
        "gate_id": gate_id,
        "status": "approved",
        "choice": choice_clean,
        "reviewer": (reviewer or "human_researcher").strip(),
        "approval_channel": channel,
        "confirm_phrase_sha256": phrase_digest,
        "prepared_at": prep.get("prepared_at"),
        "approved_at": now_iso,
        "elapsed_sec": round(elapsed, 3),
        "cooldown_required_sec": round(eff_cooldown, 3),
        "constraints": {
            "gpus": gpus.strip(),
            "max_days": int(max_days),
            "human_note": re.sub(r"\s+", " ", human_note.strip()),
        },
        "bound_artifacts": current_bound,
    }
    atomic_write_json(
        approval_path,
        approval_payload,
        project_dir=project_dir,
        caller=f"gate_lock.approve:{gate_id}",
    )
    return approval_payload


def verify_upstream_gates(
    project_dir: Path,
    approval_path: Path,
    *,
    expected_gate_id: str | None = None,
    min_cooldown_sec: float = DEFAULT_COOLDOWN_SEC,
) -> VerifiedBusSnapshot:
    """Fail-Closed zero-TOCTOU verification: reads every bound file once into memory and checks SHA-256."""
    if not approval_path.is_file():
        raise GateError(f"Missing required HITL approval lock: {approval_path}", exit_code=2)

    try:
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GateError(f"Cannot parse approval lock '{approval_path}': {exc}", exit_code=2) from exc

    if not isinstance(approval, dict) or approval.get("status") != "approved":
        raise GateError(f"Approval lock '{approval_path}' does not carry status='approved'", exit_code=2)

    gate_id = str(approval.get("gate_id") or "")
    if expected_gate_id and gate_id != expected_gate_id:
        raise GateError(f"Approval gate_id mismatch: expected '{expected_gate_id}', got '{gate_id}'", exit_code=2)

    channel = str(approval.get("approval_channel") or "")
    if channel not in {"tty_direct", "agent_relayed"}:
        raise GateError(f"Invalid approval_channel='{channel}' in '{approval_path}'", exit_code=2)

    elapsed = float(approval.get("elapsed_sec") or 0.0)
    if elapsed < float(min_cooldown_sec):
        raise GateError(
            f"Approval lock '{approval_path}' failed cooldown audit: elapsed_sec={elapsed:.2f} < {min_cooldown_sec:.1f}s",
            exit_code=2,
        )

    if channel == "agent_relayed":
        p_sha = str(approval.get("confirm_phrase_sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", p_sha):
            raise GateError(f"Relayed approval lock '{approval_path}' missing valid 64-hex confirm_phrase_sha256", exit_code=2)

    constraints = approval.get("constraints")
    if not isinstance(constraints, dict):
        raise GateError(f"Approval lock '{approval_path}' missing constraints object", exit_code=2)
    gpus = str(constraints.get("gpus") or "").strip()
    max_days = constraints.get("max_days")
    note = str(constraints.get("human_note") or "").strip()
    if not gpus or gpus.lower() in FORBIDDEN_STUB_PHRASES:
        raise GateError(f"Approval lock '{approval_path}' has empty or stub constraints.gpus", exit_code=2)
    if not isinstance(max_days, int) or max_days <= 0:
        raise GateError(f"Approval lock '{approval_path}' has invalid constraints.max_days", exit_code=2)
    if len(note) < 15 or TEMPLATE_NOTE_RE.match(note):
        raise GateError(f"Approval lock '{approval_path}' has stub or too-short constraints.human_note", exit_code=2)

    bound = approval.get("bound_artifacts")
    if not isinstance(bound, dict) or not bound:
        raise GateError(f"Approval lock '{approval_path}' has empty bound_artifacts", exit_code=2)

    for req_bus in collect_upstream_bus_rel_paths(project_dir):
        if req_bus not in bound:
            raise GateError(
                f"Upstream bus file '{req_bus}' exists on disk but is unbound in '{approval_path}'",
                exit_code=2,
            )

    raw_by_rel: dict[str, bytes] = {}
    sha_by_rel: dict[str, str] = {}
    tampered: list[str] = []
    for rel, meta in bound.items():
        norm = str(rel).replace("\\", "/").lstrip("/")
        full = (project_dir / norm).resolve()
        if not full.is_file():
            tampered.append(f"{norm} (deleted)")
            continue
        raw = full.read_bytes()
        digest = sha256_bytes(raw)
        exp_sha = str((meta or {}).get("sha256") or "")
        if not exp_sha or digest != exp_sha:
            tampered.append(f"{norm} (sha256 mismatch)")
            continue
        raw_by_rel[norm] = raw
        sha_by_rel[norm] = digest

    if tampered:
        raise GateError(
            f"Direction Lock broken — bound artifact(s) modified after approval in '{gate_id}': {tampered}",
            exit_code=2,
        )

    return VerifiedBusSnapshot(
        project_dir=project_dir,
        gate_id=gate_id,
        approval_path=approval_path,
        approval=approval,
        raw_bytes_by_rel=raw_by_rel,
        sha256_by_rel=sha_by_rel,
    )
