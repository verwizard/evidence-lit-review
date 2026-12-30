#!/usr/bin/env python3
"""Cryptographic HITL cooldown + confirm-phrase/constraint state lock CLI for evidence-exp-architect."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import atomic_write_text  # noqa: E402
from evidence_core.bus_schema import record_verification_tool  # noqa: E402
from evidence_core.gate_lock import (  # noqa: E402
    DEFAULT_COOLDOWN_SEC,
    GateError,
    approve_gate,
    prepare_gate,
    verify_upstream_gates,
)

UNEDITED_PRIOR_RE = re.compile(r"<RECORD_[A-Z0-9_]+>")


def _render_gate1_brief(
    *,
    candidates: list[dict[str, object]],
    novelty: dict[str, object],
) -> str:
    nov_by_id = {str(c.get("candidate_id")): c for c in (novelty.get("candidates") or []) if isinstance(c, dict)}
    nov_warnings = [str(w) for w in (novelty.get("warnings") or []) if str(w).strip()]
    lines = [
        "# Gate 1 Contrastive Candidate Review (`exp_gate1`)",
        "",
        "Review the evidence-anchored hypotheses and live dual-window anti-scoop findings below. "
        "Approving Gate 1 only authorizes generating paper experimental blueprints and blank preregistration tables in `exp_plan/` (no training or GPU code is executed). "
        "Select one candidate and provide your custom confirmation phrase, hardware envelope, calendar-day budget (`--max-days`), and execution note in the next turn.",
        "",
    ]
    if nov_warnings:
        lines.extend(
            [
                "> [!WARNING]",
                f"> **Degraded Live Anti-Scoop Recall ({len(nov_warnings)} API warning(s))**: "
                "One or more external novelty queries encountered rate limiting or network errors. "
                "High ClaimNov scores below may reflect incomplete recent-window coverage; inspect `exp_plan/novelty_audit.json` or re-run `novelty_probe.py` before final commitment.",
            ]
        )
        for w in nov_warnings[:5]:
            lines.append(f"> - `{w}`")
        lines.append("")
    lines.extend(
        [
            "| ID | Orthogonality Level | Mechanism Class | ClaimNov Score | Worst External Collision | 48h MVE Sketch | Full Compute |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for cand in candidates:
        cid = str(cand.get("candidate_id") or "")
        nov = nov_by_id.get(cid, {})
        n_score = nov.get("claimnov_novelty_score", "n/a")
        c_lvl = nov.get("worst_external_collision_level", "n/a")
        piv = " (Pivot Alert)" if nov.get("pivot_required") else ""
        lines.append(
            f"| **{cid}**: {cand.get('title', '')} | `{cand.get('orthogonality_level', '')}` | "
            f"`{cand.get('new_mechanism_class', '')}` | `{n_score}` | `Level {c_lvl}`{piv} | "
            f"{cand.get('mve_48h_sketch', '')} | {cand.get('estimated_gpu_hours', '')} |"
        )

    lines.append("")
    for cand in candidates:
        cid = str(cand.get("candidate_id") or "")
        nov = nov_by_id.get(cid, {})
        lines.extend(
            [
                f"## {cid}: {cand.get('title', '')}",
                "",
                f"- **Core Falsifiable Hypothesis**: {cand.get('core_hypothesis', '')}",
            ]
        )
        anchors = cand.get("empirical_anchors") or []
        anc_strs = [
            f"{a.get('ref_no')} (`{a.get('record_id')}`, {a.get('locator')}): {a.get('failure_mode')}"
            for a in anchors
            if isinstance(a, dict)
        ]
        lines.append("- **Upstream Empirical Failure Anchors**: " + "; ".join(anc_strs))
        hook = cand.get("code_or_math_anchor") or {}
        if isinstance(hook, dict):
            lines.append(
                f"- **Formula-to-Code Hook**: Baseline {hook.get('baseline_ref', '')} -> "
                f"`{hook.get('repo_or_module', '')}` ({hook.get('equation_or_hook', '')}) -> {hook.get('intervention', '')}"
            )
        ext_pool: list[dict[str, object]] = []
        seen_ext_titles: set[str] = set()
        for cl in nov.get("claims") or []:
            for h in (cl.get("matched_hits") or []):
                if isinstance(h, dict) and not h.get("in_upstream_corpus"):
                    t_key = str(h.get("title") or "").strip().lower()
                    if t_key and t_key not in seen_ext_titles:
                        seen_ext_titles.add(t_key)
                        ext_pool.append(h)
        ext_pool.sort(
            key=lambda item: (
                int(item.get("collision_level_1_to_5") or 5),
                -float(item.get("entailment_score") or 0.0),
            )
        )
        top_ext = [
            f"Level {h.get('collision_level_1_to_5')} [{h.get('window')}/{h.get('origin_source')}]: "
            f"*{h.get('title')}* ({h.get('year')})"
            for h in ext_pool[:3]
        ]
        lines.append(
            "- **Closest External Anti-Scoop Hits**: "
            + ("; ".join(top_ext) if top_ext else "No high-overlap external papers found outside upstream corpus.")
        )
        lines.append(f"- **Primary Failure Risk**: {cand.get('primary_risk', '')}")
        lines.append("")

    cand_list = ", ".join(f"`{c.get('candidate_id')}`" for c in candidates if isinstance(c, dict) and c.get("candidate_id"))
    lines.extend(
        [
            "## Researcher Confirmation",
            "",
            f"Reply in the next turn (after reviewing for at least 15 seconds) with your chosen candidate ({cand_list}), "
            "a custom non-generic confirmation phrase (not `ok`/`yes`), your GPU envelope, calendar-day budget (`--max-days`), and a brief decision rationale. "
            'Example: `"Choose H01 | Phrase: P001-PLAN-ONLY-1230 | 1xRTX4060Ti-16GB | 45 days | Paper-only MVE blueprint first"` '
            "(maps to `--choice`, `--confirm-phrase`, `--gpus`, `--max-days`, `--human-note`).",
            "",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--action", choices=("prepare", "approve", "verify", "status"), required=True)
    parser.add_argument("--gate", choices=("exp_gate1", "exp_gate2"), default="exp_gate1")
    parser.add_argument("--choice", default="", help="Selected candidate ID (exp_gate1) or Go/Kill/Pivot (exp_gate2)")
    parser.add_argument("--confirm-phrase", default="", help="Researcher-chosen non-generic confirmation phrase")
    parser.add_argument("--gpus", default="", help="Concrete GPU hardware envelope (e.g. '1xRTX4060Ti-16GB')")
    parser.add_argument("--max-days", type=int, default=0, help="Maximum calendar days budgeted")
    parser.add_argument("--human-note", default="", help="Researcher decision rationale and boundary note (>=15 chars)")
    parser.add_argument("--reviewer", default="human_researcher", help="Reviewer identifier")
    parser.add_argument("--strict-tty", action="store_true", help="Require direct interactive TTY terminal execution")
    parser.add_argument("--cooldown-sec", type=float, default=DEFAULT_COOLDOWN_SEC, help="Minimum seconds between prepare and approve")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    exp_dir = project / "exp_plan"
    approval_path = exp_dir / "gates" / f"{args.gate}.approval.json"

    try:
        if args.action == "prepare":
            if args.gate == "exp_gate1":
                prior_path = exp_dir / "human_prior.md"
                cand_path = exp_dir / "candidates.json"
                nov_path = exp_dir / "novelty_audit.json"
                for req in (prior_path, cand_path, nov_path):
                    if not req.is_file():
                        raise GateError(f"Missing required pre-gate file: {req.relative_to(project)}", exit_code=2)
                prior_text = prior_path.read_text(encoding="utf-8")
                if UNEDITED_PRIOR_RE.search(prior_text):
                    raise GateError("exp_plan/human_prior.md still contains unedited <RECORD_...> template markers", exit_code=2)
                candidates = json.loads(cand_path.read_text(encoding="utf-8"))
                if not isinstance(candidates, list) or len(candidates) < 3:
                    raise GateError("exp_plan/candidates.json must contain >= 3 orthogonal candidates before Gate 1", exit_code=2)
                levels = {str(c.get("orthogonality_level") or "") for c in candidates if isinstance(c, dict)} - {""}
                if len(levels) < 2:
                    raise GateError("Candidates must span >= 2 distinct orthogonality_level values", exit_code=2)
                novelty = json.loads(nov_path.read_text(encoding="utf-8"))
                nov_ids = {str(c.get("candidate_id")) for c in (novelty.get("candidates") or []) if isinstance(c, dict)}
                cand_ids = [str(c.get("candidate_id")) for c in candidates if isinstance(c, dict) and c.get("candidate_id")]
                missing_nov = [cid for cid in cand_ids if cid not in nov_ids]
                if missing_nov:
                    raise GateError(f"novelty_audit.json is missing candidates: {missing_nov} (run novelty_probe.py)", exit_code=2)

                brief_md = _render_gate1_brief(candidates=candidates, novelty=novelty)
                atomic_write_text(exp_dir / "gate1_candidates.md", brief_md, project_dir=project, caller="gate.py:prepare")
                prep = prepare_gate(
                    project,
                    gate_id="exp_gate1",
                    candidate_ids=cand_ids,
                    stage_rel_paths=[
                        "exp_plan/human_prior.md",
                        "exp_plan/candidates.json",
                        "exp_plan/novelty_audit.json",
                        "exp_plan/gate1_candidates.md",
                    ],
                    review_doc_rel_path="exp_plan/gate1_candidates.md",
                )
            else:
                mve_doc = exp_dir / "mve_preregistration.md"
                mve_res = exp_dir / "mve_result.json"
                for req in (mve_doc, mve_res, exp_dir / "gates" / "exp_gate1.approval.json"):
                    if not req.is_file():
                        raise GateError(f"Missing required pre-gate2 file: {req.relative_to(project)}", exit_code=2)
                prep = prepare_gate(
                    project,
                    gate_id="exp_gate2",
                    candidate_ids=["Go", "Kill", "Pivot"],
                    stage_rel_paths=[
                        "exp_plan/gates/exp_gate1.approval.json",
                        "exp_plan/mve_preregistration.md",
                        "exp_plan/mve_result.json",
                    ],
                    review_doc_rel_path="exp_plan/mve_preregistration.md",
                )
            record_verification_tool(exp_dir / "exp_metadata.json", "gate.py:prepare")
            print(
                json.dumps(
                    {
                        "status": "prepared_awaiting_human",
                        "gate": args.gate,
                        "prepared_at": prep["prepared_at"],
                        "candidate_ids": prep["candidate_ids"],
                        "review_doc": prep["review_doc"],
                        "bound_files_count": len(prep["bound_artifacts"]),
                        "next_step": "PAUSE NOW. Wait for researcher choice, custom confirm_phrase, and GPU/day bounds in the next turn.",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.action == "approve":
            approved = approve_gate(
                project,
                gate_id=args.gate,
                approval_path=approval_path,
                choice=args.choice,
                confirm_phrase=args.confirm_phrase,
                gpus=args.gpus,
                max_days=args.max_days,
                human_note=args.human_note,
                reviewer=args.reviewer,
                strict_tty=args.strict_tty,
                cooldown_sec=args.cooldown_sec,
            )
            record_verification_tool(exp_dir / "exp_metadata.json", f"gate.py:approve:{args.gate}")
            print(
                json.dumps(
                    {
                        "status": "approved",
                        "gate": args.gate,
                        "choice": approved["choice"],
                        "approval_channel": approved["approval_channel"],
                        "elapsed_sec": approved["elapsed_sec"],
                        "approval_file": str(approval_path),
                        "bound_files_count": len(approved["bound_artifacts"]),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.action == "verify":
            snap = verify_upstream_gates(
                project,
                approval_path,
                expected_gate_id=args.gate,
                min_cooldown_sec=args.cooldown_sec,
            )
            print(
                json.dumps(
                    {
                        "status": "verified",
                        "gate": snap.gate_id,
                        "choice": snap.approval.get("choice"),
                        "approval_channel": snap.approval.get("approval_channel"),
                        "verified_files_count": len(snap.sha256_by_rel),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        # status
        prep_file = project / ".evidence_state" / f"gate_prep_{args.gate}.json"
        print(
            json.dumps(
                {
                    "gate": args.gate,
                    "prepared": prep_file.is_file(),
                    "approved": approval_path.is_file(),
                    "approval_path": str(approval_path) if approval_path.is_file() else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except GateError as exc:
        print(
            json.dumps(
                {
                    "status": "gate_blocked",
                    "gate": args.gate,
                    "action": args.action,
                    "error": str(exc),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
