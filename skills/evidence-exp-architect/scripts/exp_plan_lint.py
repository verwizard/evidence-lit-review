#!/usr/bin/env python3
"""Seven-gate Fail-Closed deterministic linter for evidence-exp-architect (supports --blind-audit)."""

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

from evidence_core.atomic_io import (  # noqa: E402
    atomic_write_json,
    read_csv_rows,
    read_text_with_fallback,
    sha256_file,
)
from evidence_core.bus_schema import (  # noqa: E402
    HUMAN_VERIFICATION_STATUSES,
    record_verification_tool,
    verify_bus_compatibility,
)
from evidence_core.gate_lock import GateError, VerifiedBusSnapshot, verify_upstream_gates  # noqa: E402

ALLOWED_ORTHOGONALITY_LEVELS = {
    "L1_selection_or_diagnostic",
    "L2_training_or_objective",
    "L3_representation_or_solver",
}
ALLOWED_MECHANISM_CLASSES = {
    "diagnostic_or_selection_criterion",
    "training_dynamics_or_curriculum",
    "weight_space_or_bn_calibration",
    "representation_or_architecture",
    "geometric_or_solver_constraint",
    "uncertainty_or_rejection_rule",
}
TWEAK_TRAP_ONLY_RE = re.compile(
    r"^\s*(?:tune|sweep|adjust|grid[\s\-]*search)\s+(?:learning\s+rate|lr|weight\s+decay|dropout|batch\s+size|loss\s+weight|hyperparameter)s?\s*$",
    re.IGNORECASE,
)
FULLTEXT_LOCATOR_RE = re.compile(
    r"\bpp?\.?\s*\d|\bpages?\s*\d|\bsec(?:tion)?s?\b|\btables?\b|\bfigs?\b|\bfigures?\b"
    r"|\beq(?:uation)?s?\b|\bappendix\b|\bapp\.?\b|\bchap(?:ter)?s?\b|§"
    r"|第\s*[0-9一二三四五六七八九十]+\s*[节章页]|表\s*\d|图\s*\d|附录",
    re.IGNORECASE,
)
ABSTRACT_ONLY_RE = re.compile(r"^\s*(?:abstract|摘要|metadata|title)\s*$", re.IGNORECASE)
PREREG_STEPS = ("LOCK", "FALSIFIABLE", "FREEZE", "EXECUTE", "SEPARATE")
DECISION_TOKENS_RE = {
    "Go": re.compile(r"\bGo\b|推进|通过判据", re.IGNORECASE),
    "Kill": re.compile(r"\bKill\b|止损|终止", re.IGNORECASE),
    "Pivot": re.compile(r"\bPivot\b|转向|备选", re.IGNORECASE),
}
REF_RE = re.compile(r"(?<![A-Za-z0-9_`])\[(\d+)\](?![`\(])")
BACKTICK_REF_RE = re.compile(r"`\[(\d+)\]`")
PLACEHOLDER_RESIDUE_RE = re.compile(
    r"<RECORD_[A-Z0-9_]+>|【待补充】|\[请填写\]|\bTBD\b|\bTODO\b|待核实|待补充|此处建议配图|（仅作示例）|（模拟数据）",
    re.IGNORECASE,
)
AI_DISCLOSURE_RE = re.compile(
    r"Cochrane[\s\-]+RAISE|PRISMA-AI|human_verification_status|人工复核|AI\s*辅助",
    re.IGNORECASE,
)
ABLATION_REQUIRED_COLS = [
    "ablation_id",
    "component_or_factor",
    "variant_name",
    "hypothesis_tested",
    "held_constant",
    "primary_metric",
    "expected_direction",
    "log_source_path",
    "log_sha256",
    "observed_value",
    "human_closed",
    "notes",
]


def _strip_fenced_code(md: str) -> str:
    return re.sub(r"```.*?```", " ", md or "", flags=re.DOTALL)


def _sanitize_blind_msg(msg: str) -> str:
    cleaned = re.sub(r"\(allowed:\s*\[[^\]]+\]\)", "(outside controlled vocabulary)", msg)
    return cleaned


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument(
        "--mode",
        choices=("auto", "latex-paper", "zh-thesis", "both"),
        default="auto",
        help="Deliverable genre mode to validate (default: auto from exp_metadata.json)",
    )
    parser.add_argument("--strict", action="store_true", help="Upgrade missing disclosures or unverified checks to errors")
    parser.add_argument("--blind-audit", action="store_true", help="Run read-only blank-context audit with on-disk SHA-256 manifest")
    parser.add_argument("--output", help="Optional JSON report path")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    exp_dir = project / "exp_plan"
    issues: list[dict[str, str]] = []

    def add_issue(severity: str, file_rel: str, message: str) -> None:
        issues.append({"severity": severity, "file": file_rel, "message": message})

    ok_bus, bus_errs = verify_bus_compatibility(project)
    for err in bus_errs:
        add_issue("error", "datapackage.json", err)

    # Gate 1: Cryptographic HITL approval lock & zero-TOCTOU in-memory bus snapshot
    approval_path = exp_dir / "gates" / "exp_gate1.approval.json"
    snap: VerifiedBusSnapshot | None = None
    try:
        snap = verify_upstream_gates(project, approval_path, expected_gate_id="exp_gate1")
    except GateError as exc:
        add_issue("error", "exp_plan/gates/exp_gate1.approval.json", str(exc))

    # Load exp_metadata.json
    exp_meta: dict[str, object] = {}
    exp_meta_path = exp_dir / "exp_metadata.json"
    if not exp_meta_path.is_file():
        add_issue("error", "exp_plan/exp_metadata.json", "Missing required exp_metadata.json")
    else:
        try:
            exp_meta = json.loads(exp_meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            add_issue("error", "exp_plan/exp_metadata.json", f"Invalid JSON: {exc}")

    mode = args.mode if args.mode != "auto" else str(exp_meta.get("mode") or "both")
    if mode not in {"latex-paper", "zh-thesis", "both"}:
        mode = "both"

    # Read upstream reference_map & comparison_matrix from verified snapshot if available, else disk
    if snap is not None and snap.has_file("reference_map.csv"):
        ref_map = snap.read_csv("reference_map.csv")
        comp_matrix = snap.read_csv("comparison_matrix.csv") if snap.has_file("comparison_matrix.csv") else []
    else:
        ref_map = read_csv_rows(project / "reference_map.csv")
        comp_matrix = read_csv_rows(project / "comparison_matrix.csv")

    valid_ref_nos = {(r.get("ref_no") or "").strip() for r in ref_map if (r.get("ref_no") or "").strip()}
    valid_ref_ints = {
        int(m.group(1))
        for r in valid_ref_nos
        for m in [re.fullmatch(r"\[(\d+)\]", r)]
        if m is not None
    }
    valid_record_ids = {(r.get("record_id") or "").strip() for r in ref_map if (r.get("record_id") or "").strip()}

    # Gate 2: Empirical & formula-to-code anchors + anti-Tweak-Trap + orthogonality
    candidates: list[dict[str, object]] = []
    if snap is not None and snap.has_file("exp_plan/candidates.json"):
        raw_cands = snap.read_json_any("exp_plan/candidates.json")
        if isinstance(raw_cands, list):
            candidates = [c for c in raw_cands if isinstance(c, dict)]
    elif (exp_dir / "candidates.json").is_file():
        try:
            raw_cands = json.loads((exp_dir / "candidates.json").read_text(encoding="utf-8"))
            if isinstance(raw_cands, list):
                candidates = [c for c in raw_cands if isinstance(c, dict)]
        except (OSError, json.JSONDecodeError) as exc:
            add_issue("error", "exp_plan/candidates.json", f"Invalid JSON: {exc}")
    else:
        add_issue("error", "exp_plan/candidates.json", "Missing exp_plan/candidates.json")

    if len(candidates) < 3:
        add_issue("error", "exp_plan/candidates.json", f"Expected >= 3 candidate hypotheses, found {len(candidates)}")

    seen_levels: set[str] = set()
    cand_by_id: dict[str, dict[str, object]] = {}
    for cand in candidates:
        cid = str(cand.get("candidate_id") or "").strip() or "?"
        cand_by_id[cid] = cand
        lvl = str(cand.get("orthogonality_level") or "").strip()
        if lvl not in ALLOWED_ORTHOGONALITY_LEVELS:
            add_issue(
                "error",
                "exp_plan/candidates.json",
                f"{cid} has invalid orthogonality_level='{lvl}' (allowed: {sorted(ALLOWED_ORTHOGONALITY_LEVELS)})",
            )
        else:
            seen_levels.add(lvl)

        mclass = str(cand.get("new_mechanism_class") or "").strip()
        if mclass not in ALLOWED_MECHANISM_CLASSES:
            add_issue(
                "error",
                "exp_plan/candidates.json",
                f"{cid} missing or invalid new_mechanism_class='{mclass}' (anti-Tweak-Trap check; allowed: {sorted(ALLOWED_MECHANISM_CLASSES)})",
            )

        anchors = cand.get("empirical_anchors")
        if not isinstance(anchors, list) or len(anchors) < 2:
            add_issue("error", "exp_plan/candidates.json", f"{cid} must bind >= 2 upstream empirical_anchors")
        else:
            for anc in anchors:
                if not isinstance(anc, dict):
                    continue
                rno = str(anc.get("ref_no") or "").strip()
                rid = str(anc.get("record_id") or "").strip()
                loc = str(anc.get("locator") or "").strip()
                if rno not in valid_ref_nos:
                    add_issue("error", "exp_plan/candidates.json", f"{cid} cites unknown upstream ref_no '{rno}'")
                if rid and rid not in valid_record_ids:
                    add_issue("error", "exp_plan/candidates.json", f"{cid} cites unknown upstream record_id '{rid}'")
                if not loc or ABSTRACT_ONLY_RE.match(loc) or not FULLTEXT_LOCATOR_RE.search(loc):
                    add_issue(
                        "error",
                        "exp_plan/candidates.json",
                        f"{cid} empirical anchor ({rno}) lacks concrete full-text section/page/table locator: '{loc}'",
                    )

        hook = cand.get("code_or_math_anchor")
        if not isinstance(hook, dict):
            add_issue("error", "exp_plan/candidates.json", f"{cid} missing code_or_math_anchor object")
        else:
            bref = str(hook.get("baseline_ref") or "").strip()
            mod = str(hook.get("repo_or_module") or "").strip()
            eq = str(hook.get("equation_or_hook") or "").strip()
            interv = str(hook.get("intervention") or "").strip()
            if bref not in valid_ref_nos or not mod or not eq or not interv:
                add_issue(
                    "error",
                    "exp_plan/candidates.json",
                    f"{cid} code_or_math_anchor must specify valid baseline_ref, repo_or_module, equation_or_hook, and intervention",
                )
            if TWEAK_TRAP_ONLY_RE.match(interv):
                add_issue(
                    "error",
                    "exp_plan/candidates.json",
                    f"{cid} intervention '{interv}' triggered Tweak-Trap filter (pure scalar hyperparameter tuning)",
                )

    if candidates and len(seen_levels) < 2:
        add_issue("error", "exp_plan/candidates.json", "Candidates must span >= 2 distinct orthogonality_level values")

    # Gate 3: Dual-Window ClaimNov Anti-Scoop Completeness
    approved_choice = str(snap.approval.get("choice") or "") if snap is not None else ""
    novelty: dict[str, object] = {}
    if snap is not None and snap.has_file("exp_plan/novelty_audit.json"):
        novelty = snap.read_json("exp_plan/novelty_audit.json")
    elif (exp_dir / "novelty_audit.json").is_file():
        try:
            novelty = json.loads((exp_dir / "novelty_audit.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            add_issue("error", "exp_plan/novelty_audit.json", f"Invalid JSON: {exc}")
    else:
        add_issue("error", "exp_plan/novelty_audit.json", "Missing exp_plan/novelty_audit.json")

    if novelty:
        wins = novelty.get("windows") or {}
        if not isinstance(wins, dict) or "recent_0_6m" not in wins or "broad_6_24m" not in wins:
            add_issue("error", "exp_plan/novelty_audit.json", "Missing dual-window definitions (recent_0_6m and broad_6_24m)")
        nov_cands = {str(c.get("candidate_id")): c for c in (novelty.get("candidates") or []) if isinstance(c, dict)}
        for cid in cand_by_id:
            if cid not in nov_cands:
                add_issue("error", "exp_plan/novelty_audit.json", f"Candidate '{cid}' missing from novelty_audit.json")
                continue
            nc = nov_cands[cid]
            for cl in (nc.get("claims") or []):
                if not cl.get("recent_window_sources") or not cl.get("broad_window_sources"):
                    add_issue(
                        "error",
                        "exp_plan/novelty_audit.json",
                        f"{cid} claim '{cl.get('claim_id')}' missing dual-window source coverage",
                    )
        if approved_choice and approved_choice in nov_cands:
            sel_nov = nov_cands[approved_choice]
            if int(sel_nov.get("worst_external_collision_level") or 5) == 1 and not str(sel_nov.get("differentiation_note") or "").strip():
                add_issue(
                    "error",
                    "exp_plan/novelty_audit.json",
                    f"Approved candidate '{approved_choice}' has unresolved Level 1 full scoop collision without differentiation_note/pivot",
                )

    # Gate 4: 5-Step 48h MVE Preregistration Completeness
    mve_path = exp_dir / "mve_preregistration.md"
    if not mve_path.is_file():
        add_issue("error", "exp_plan/mve_preregistration.md", "Missing exp_plan/mve_preregistration.md")
    else:
        mve_text = read_text_with_fallback(mve_path)
        for step_kw in PREREG_STEPS:
            if not re.search(rf"^#{{1,4}}\s+.*\b{step_kw}\b", mve_text, flags=re.MULTILINE | re.IGNORECASE):
                add_issue("error", "exp_plan/mve_preregistration.md", f"Missing required preregistration section heading: {step_kw}")
        for d_name, d_re in DECISION_TOKENS_RE.items():
            if not d_re.search(mve_text):
                add_issue("error", "exp_plan/mve_preregistration.md", f"Missing explicit '{d_name}' decision criterion in MVE preregistration")
        if approved_choice and approved_choice not in mve_text:
            add_issue(
                "error",
                "exp_plan/mve_preregistration.md",
                f"MVE preregistration does not reference the Gate-1 approved candidate '{approved_choice}'",
            )
        res_m = PLACEHOLDER_RESIDUE_RE.search(_strip_fenced_code(mve_text))
        if res_m:
            add_issue("error", "exp_plan/mve_preregistration.md", f"Contains placeholder or AI residue token: '{res_m.group(0)}'")

    # Gate 6: Ablation Matrix & Anti-FABSCORE Log-Hash Integrity
    ab_path = exp_dir / "ablation_matrix.csv"
    ab_rows: list[dict[str, str]] = []
    if not ab_path.is_file():
        add_issue("error", "exp_plan/ablation_matrix.csv", "Missing exp_plan/ablation_matrix.csv")
    else:
        ab_rows = read_csv_rows(ab_path)
        if len(ab_rows) < 3:
            add_issue("error", "exp_plan/ablation_matrix.csv", f"Expected >= 3 ablation/control rows, found {len(ab_rows)}")
        if ab_rows:
            missing_ab_cols = [c for c in ABLATION_REQUIRED_COLS if c not in ab_rows[0]]
            if missing_ab_cols:
                add_issue("error", "exp_plan/ablation_matrix.csv", f"Missing required columns: {missing_ab_cols}")
        seen_aids: set[str] = set()
        for idx, r in enumerate(ab_rows, start=1):
            aid = (r.get("ablation_id") or "").strip() or f"row_{idx}"
            if aid in seen_aids:
                add_issue("error", "exp_plan/ablation_matrix.csv", f"Duplicate ablation_id '{aid}'")
            seen_aids.add(aid)
            for req_c in ("component_or_factor", "variant_name", "hypothesis_tested", "held_constant", "primary_metric"):
                if not (r.get(req_c) or "").strip():
                    add_issue("error", "exp_plan/ablation_matrix.csv", f"{aid} has empty required column '{req_c}'")
            hc = (r.get("human_closed") or "").strip().lower()
            if hc not in {"pending", "true"}:
                add_issue("error", "exp_plan/ablation_matrix.csv", f"{aid} has invalid human_closed='{hc}' (allowed: ['pending', 'true'])")
            obs = (r.get("observed_value") or "").strip()
            lpath = (r.get("log_source_path") or "").strip()
            lsha = (r.get("log_sha256") or "").strip()
            if obs:
                if not lpath or not re.fullmatch(r"[0-9a-f]{64}", lsha):
                    add_issue(
                        "error",
                        "exp_plan/ablation_matrix.csv",
                        f"{aid} populates observed_value='{obs}' without valid log_source_path and 64-hex log_sha256 (FABSCORE violation)",
                    )
                else:
                    resolved = (project / lpath).resolve() if not Path(lpath).is_absolute() else Path(lpath).resolve()
                    if not resolved.is_file():
                        add_issue("error", "exp_plan/ablation_matrix.csv", f"{aid} log_source_path '{lpath}' not found on disk")
                    elif sha256_file(resolved) != lsha:
                        add_issue("error", "exp_plan/ablation_matrix.csv", f"{aid} log_sha256 does not match on-disk file '{lpath}'")

    # Gate 5 & Gate 7: Genre Deliverables, Baseline Parity, Citations & Disclosure
    expected_docs: list[str] = []
    if mode in {"latex-paper", "both"}:
        expected_docs.append("exp_plan/experiment_blueprint.md")
    if mode in {"zh-thesis", "both"}:
        expected_docs.append("exp_plan/proposal_zh.md")

    comparable_refs: set[int] = set()
    for crow in comp_matrix:
        if (crow.get("comparison_validity") or "").strip() in {"comparable", "partially_comparable"}:
            for col in ("ref_a", "ref_b"):
                m = re.fullmatch(r"\[(\d+)\]", (crow.get(col) or "").strip())
                if m:
                    comparable_refs.add(int(m.group(1)))

    all_doc_cited_refs: set[int] = set()
    disc_sev = "error" if args.strict else "warning"

    for rel_doc in expected_docs:
        dpath = project / rel_doc
        if not dpath.is_file():
            add_issue("error", rel_doc, f"Missing required deliverable for mode='{mode}'")
            continue
        raw_doc = read_text_with_fallback(dpath)
        clean_doc = _strip_fenced_code(raw_doc)
        if len(clean_doc.strip()) < 400:
            add_issue("error", rel_doc, "Deliverable prose is too short (< 400 chars)")

        bt_hits = BACKTICK_REF_RE.findall(clean_doc)
        if bt_hits:
            add_issue("warning", rel_doc, f"Backtick-wrapped citation markers found (use plain [N]): {bt_hits[:5]}")

        cited_nums = {int(n) for n in REF_RE.findall(clean_doc)}
        all_doc_cited_refs.update(cited_nums)
        unknown_refs = sorted(n for n in cited_nums if n not in valid_ref_ints and not (1990 <= n <= 2035))
        if unknown_refs:
            add_issue("error", rel_doc, f"Cites unknown upstream reference numbers: {unknown_refs}")
        if len(cited_nums & valid_ref_ints) < 2:
            add_issue("error", rel_doc, "Blueprint must cite >= 2 verified upstream [N] references")

        if approved_choice and approved_choice not in raw_doc:
            add_issue("error", rel_doc, f"Deliverable does not mention Gate-1 locked hypothesis '{approved_choice}'")

        res_m = PLACEHOLDER_RESIDUE_RE.search(clean_doc)
        if res_m:
            add_issue("error", rel_doc, f"Contains placeholder or AI process residue: '{res_m.group(0)}'")

        if not AI_DISCLOSURE_RE.search(clean_doc):
            add_issue(disc_sev, rel_doc, "Missing Cochrane RAISE 2026 / PRISMA-AI assistance and human verification disclosure")

    if comparable_refs and expected_docs and not (all_doc_cited_refs & comparable_refs):
        add_issue(
            "error",
            expected_docs[0],
            f"Deliverables fail to cite any protocol-comparable baseline from upstream comparison_matrix.csv ({sorted(comparable_refs)})",
        )

    # Check exp_metadata.json disclosure object
    disc = exp_meta.get("ai_assistance_disclosure")
    if not isinstance(disc, dict):
        add_issue(disc_sev, "exp_plan/exp_metadata.json", "Missing ai_assistance_disclosure object")
    else:
        if not str(disc.get("model_or_agent") or "").strip():
            add_issue(disc_sev, "exp_plan/exp_metadata.json", "ai_assistance_disclosure.model_or_agent is empty")
        hvs = str(disc.get("human_verification_status") or "").strip()
        if hvs not in HUMAN_VERIFICATION_STATUSES:
            add_issue(disc_sev, "exp_plan/exp_metadata.json", f"Invalid human_verification_status='{hvs}'")

    if args.blind_audit:
        for item in issues:
            item["message"] = _sanitize_blind_msg(item["message"])

    err_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    status = "pass" if err_count == 0 else "fail"

    report: dict[str, object] = {
        "project_dir": str(project),
        "audit_mode": "blind_audit" if args.blind_audit else "standard",
        "mode": mode,
        "status": status,
        "approved_choice": approved_choice,
        "summary": {
            "errors": err_count,
            "warnings": warn_count,
        },
        "checks": {
            "candidates_count": len(candidates),
            "orthogonality_levels": len(seen_levels),
            "ablation_rows": len(ab_rows),
            "gate1_verified": snap is not None,
        },
        "issues": issues,
    }

    if args.blind_audit:
        exp_hashes: dict[str, str] = {}
        for rel_f in (
            "exp_plan/exp_metadata.json",
            "exp_plan/human_prior.md",
            "exp_plan/candidates.json",
            "exp_plan/novelty_audit.json",
            "exp_plan/gate1_candidates.md",
            "exp_plan/gates/exp_gate1.approval.json",
            "exp_plan/mve_preregistration.md",
            "exp_plan/ablation_matrix.csv",
            "exp_plan/experiment_blueprint.md",
            "exp_plan/proposal_zh.md",
        ):
            fp = project / rel_f
            if fp.is_file():
                exp_hashes[rel_f] = sha256_file(fp)
        report["artifact_hashes"] = exp_hashes
        report["upstream_bound_hashes"] = dict(snap.sha256_by_rel) if snap is not None else {}
        if args.output:
            out_p = Path(args.output).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        out_p = Path(args.output).expanduser().resolve() if args.output else (exp_dir / "exp_plan_lint_report.json")
        atomic_write_json(out_p, report, project_dir=project, caller="exp_plan_lint.py")
        record_verification_tool(exp_meta_path, "exp_plan_lint.py")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if err_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
