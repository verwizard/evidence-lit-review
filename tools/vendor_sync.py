#!/usr/bin/env python3
"""Synchronize packages/evidence_core pure-text modules into skills/*/scripts/_vendor/evidence_core/."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_SRC = REPO_ROOT / "packages" / "evidence_core"
SKILLS_DIR = REPO_ROOT / "skills"
VENDOR_FILES = (
    "__init__.py",
    "datapackage_v3.json",
    "atomic_io.py",
    "bus_schema.py",
    "gbt7714.py",
    "bibtex_utils.py",
    "numeric_grounding.py",
    "scholarly_api.py",
    "gate_lock.py",
    "docx_ooxml.py",
    "llm_batch_runner.py",
)


def _canonical_bytes(path: Path) -> bytes:
    """Normalize text line endings to LF so Windows/Linux checkouts produce identical SHA-256."""
    text = path.read_text(encoding="utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def discover_skill_dirs() -> list[Path]:
    if not SKILLS_DIR.is_dir():
        return []
    return sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())


def sync_all(*, check_only: bool = False) -> tuple[bool, dict[str, object]]:
    missing_src = [name for name in VENDOR_FILES if not (CORE_SRC / name).is_file()]
    if missing_src:
        return False, {"status": "error", "error": f"Missing source files in packages/evidence_core: {missing_src}"}

    src_bytes = {name: _canonical_bytes(CORE_SRC / name) for name in VENDOR_FILES}
    src_hashes = {name: _sha256(data) for name, data in src_bytes.items()}
    manifest_payload = {
        "source": "packages/evidence_core",
        "files": src_hashes,
    }
    manifest_bytes = (json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    skill_dirs = discover_skill_dirs()
    if not skill_dirs:
        return False, {"status": "error", "error": "No skills/* directories with SKILL.md found"}

    drifts: list[str] = []
    synced_skills: list[str] = []

    for skill_dir in skill_dirs:
        vendor_pkg = skill_dir / "scripts" / "_vendor"
        target_dir = vendor_pkg / "evidence_core"
        init_bytes = b'"""Vendored stdlib kernel package (auto-synced; do not edit manually)."""\n'

        if check_only:
            if not (vendor_pkg / "__init__.py").is_file():
                drifts.append(f"{skill_dir.name}: missing scripts/_vendor/__init__.py")
            for name, expected_data in src_bytes.items():
                dest = target_dir / name
                if not dest.is_file():
                    drifts.append(f"{skill_dir.name}: missing {name}")
                    continue
                actual_hash = _sha256(_canonical_bytes(dest))
                if actual_hash != src_hashes[name]:
                    drifts.append(
                        f"{skill_dir.name}/{name}: SHA-256 drift "
                        f"(expected {src_hashes[name][:12]}, got {actual_hash[:12]})"
                    )
            m_path = target_dir / "VENDOR_MANIFEST.json"
            if not m_path.is_file() or _sha256(_canonical_bytes(m_path)) != _sha256(manifest_bytes):
                drifts.append(f"{skill_dir.name}: VENDOR_MANIFEST.json out of sync")
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            (vendor_pkg / "__init__.py").write_bytes(init_bytes)
            for name, data in src_bytes.items():
                (target_dir / name).write_bytes(data)
            (target_dir / "VENDOR_MANIFEST.json").write_bytes(manifest_bytes)
            synced_skills.append(skill_dir.name)

    ok = len(drifts) == 0
    return ok, {
        "status": "ok" if ok else "drift_detected",
        "mode": "check" if check_only else "sync",
        "files_count": len(VENDOR_FILES),
        "skills_checked": [s.name for s in skill_dirs],
        "skills_synced": synced_skills,
        "drifts": drifts,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify zero SHA-256 drift without modifying files")
    args = parser.parse_args(argv)
    ok, report = sync_all(check_only=args.check)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
