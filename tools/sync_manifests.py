#!/usr/bin/env python3
"""Generate or verify Agent Plugins 1.0 plugin.json and .claude-plugin/ manifests from VERSION.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION_PATH = REPO_ROOT / "VERSION.json"


def build_manifests(ver: dict[str, object]) -> dict[Path, str]:
    suite_name = str(ver["suite_name"])
    version = str(ver["version"])
    description = str(ver["description"])
    author_name = str(ver["author"])
    license_id = str(ver["license"])
    homepage = str(ver["homepage"])
    repository = str(ver["repository"])
    keywords = list(ver.get("keywords") or [])
    skills = list(ver.get("skills") or [])
    skill_paths = [str(item["path"]) for item in skills]
    rel_dot_paths = [f"./{p}" for p in skill_paths]

    # 1. Root Agent Plugins 1.0 closed top-level schema (10 allowed top-level keys)
    ap_plugin = {
        "$schema": "https://agentplugins.org/schema/1.0.0/plugin.json",
        "name": suite_name,
        "version": version,
        "description": description,
        "author": {"name": author_name},
        "license": license_id,
        "homepage": homepage,
        "repository": repository,
        "keywords": keywords,
        "skills": skill_paths,
    }

    # 2. .claude-plugin/plugin.json
    claude_plugin = {
        "name": suite_name,
        "version": version,
        "description": description,
        "author": {"name": author_name},
        "license": license_id,
        "homepage": homepage,
        "repository": repository,
        "keywords": keywords,
        "skills": rel_dot_paths,
    }

    # 3. .claude-plugin/marketplace.json (explicit skill paths to prevent anthropics/skills#189 double scan)
    claude_marketplace = {
        "name": f"{suite_name}-marketplace",
        "owner": {
            "name": author_name,
            "url": f"https://github.com/{ver.get('github_handle', 'verwizard')}",
        },
        "metadata": {
            "description": description,
            "version": version,
        },
        "plugins": [
            {
                "name": suite_name,
                "description": description,
                "version": version,
                "author": {"name": author_name},
                "license": license_id,
                "homepage": homepage,
                "repository": repository,
                "source": "./",
                "strict": False,
                "skills": rel_dot_paths,
            }
        ],
    }

    def _dump(obj: object) -> str:
        return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"

    return {
        REPO_ROOT / "plugin.json": _dump(ap_plugin),
        REPO_ROOT / ".claude-plugin" / "plugin.json": _dump(claude_plugin),
        REPO_ROOT / ".claude-plugin" / "marketplace.json": _dump(claude_marketplace),
    }


def run_sync(*, check_only: bool = False) -> tuple[bool, dict[str, object]]:
    if not VERSION_PATH.is_file():
        return False, {"status": "error", "error": "Missing VERSION.json at repository root"}
    ver = json.loads(VERSION_PATH.read_text(encoding="utf-8"))
    expected = build_manifests(ver)
    drifts: list[str] = []

    for path, content in expected.items():
        rel = str(path.relative_to(REPO_ROOT)).replace("\\", "/")
        if check_only:
            if not path.is_file():
                drifts.append(f"Missing generated manifest: {rel}")
                continue
            actual = path.read_text(encoding="utf-8").replace("\r\n", "\n")
            if actual != content:
                drifts.append(f"Manifest out of sync with VERSION.json: {rel}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))

    # Also verify skill SKILL.md and evals.json versions match VERSION.json
    suite_ver = str(ver["version"])
    for item in ver.get("skills") or []:
        sname = str(item["name"])
        spath = REPO_ROOT / str(item["path"]) / "SKILL.md"
        if spath.is_file():
            stext = spath.read_text(encoding="utf-8")
            if f'version: "{suite_ver}"' not in stext:
                drifts.append(f"{sname}/SKILL.md metadata.version does not match VERSION.json ({suite_ver})")
        epath = REPO_ROOT / "evals" / sname / "evals.json"
        if epath.is_file():
            epayload = json.loads(epath.read_text(encoding="utf-8"))
            if str(epayload.get("version")) != suite_ver:
                drifts.append(f"evals/{sname}/evals.json version does not match VERSION.json ({suite_ver})")

    ok = len(drifts) == 0
    return ok, {
        "status": "ok" if ok else "drift_detected",
        "mode": "check" if check_only else "sync",
        "version": suite_ver,
        "manifests": [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in expected],
        "drifts": drifts,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check manifests and versions without writing")
    args = parser.parse_args(argv)
    ok, report = run_sync(check_only=args.check)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
