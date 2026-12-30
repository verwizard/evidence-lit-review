#!/usr/bin/env python3
"""Execute ClaimNov typed-claim decomposition & dual-window (0-6m / 6-24m) anti-scoop search."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(_SCRIPT_DIR / "_vendor"), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evidence_core.atomic_io import atomic_write_json, read_csv_rows  # noqa: E402
from evidence_core.bus_schema import fold_doi, record_verification_tool  # noqa: E402
from evidence_core.scholarly_api import (  # noqa: E402
    build_default_headers,
    normalize_scholarly_text,
    search_arxiv_window,
    search_crossref_window,
    search_openalex_window,
    search_openreview_notes,
    token_overlap_ratio,
    tokenize_concepts,
)

CLAIMNOV_DIM_WEIGHTS = {
    "Problem": 0.4,
    "Result": 0.3,
    "Methodology": 0.2,
    "Resource": 0.1,
}
RANK_DECAY_ALPHA = 0.5


def _parse_iso_date(raw: str) -> date:
    parts = [int(p) for p in raw.strip().split("-")]
    return date(parts[0], parts[1], parts[2])


def _dedupe_key(hit: dict[str, object]) -> str:
    doi = fold_doi(str(hit.get("doi") or ""))
    if doi and not doi.startswith("10.48550/arxiv."):
        return f"doi:{doi}"
    ax = str(hit.get("arxiv_id") or "").strip().lower()
    if ax:
        ax_base = ax.split("v")[0]
        return f"arxiv:{ax_base}"
    or_id = str(hit.get("openreview_id") or "").strip()
    if or_id:
        return f"openreview:{or_id}"
    return f"title:{normalize_scholarly_text(str(hit.get('title') or ''))}"


def _build_upstream_index(screening_rows: list[dict[str, str]]) -> tuple[set[str], set[str]]:
    known_keys: set[str] = set()
    known_titles: set[str] = set()
    for row in screening_rows:
        doi = fold_doi(row.get("doi") or "")
        if doi and not doi.startswith("10.48550/arxiv."):
            known_keys.add(f"doi:{doi}")
        ax = (row.get("arxiv_id") or "").strip().lower()
        if ax:
            known_keys.add(f"arxiv:{ax.split('v')[0]}")
        or_id = (row.get("openreview_id") or "").strip()
        if or_id:
            known_keys.add(f"openreview:{or_id}")
        nt = normalize_scholarly_text(row.get("title") or "")
        if nt:
            known_titles.add(nt)
            known_keys.add(f"title:{nt}")
    return known_keys, known_titles


def _score_hit_against_claim(
    *,
    candidate: dict[str, object],
    claim: dict[str, object],
    hit: dict[str, object],
) -> dict[str, object]:
    hit_blob = f"{hit.get('title') or ''} {hit.get('abstract') or ''}"
    claim_stmt = str(claim.get("statement") or "")
    cand_hyp = str(candidate.get("core_hypothesis") or "")
    cand_hook = str(((candidate.get("code_or_math_anchor") or {}) if isinstance(candidate.get("code_or_math_anchor"), dict) else {}).get("intervention") or "")
    cand_title = str(candidate.get("title") or "")

    prob_ov = round(token_overlap_ratio(cand_title, hit_blob), 3)
    mech_ov = round(max(token_overlap_ratio(claim_stmt, hit_blob), token_overlap_ratio(cand_hook, hit_blob)), 3)
    ins_ov = round(token_overlap_ratio(cand_hyp, hit_blob), 3)

    domain_terms = tokenize_concepts(f"{cand_title} {cand_hyp}")
    hit_terms = tokenize_concepts(hit_blob)
    dom_ov = round(len(domain_terms & hit_terms) / float(max(1, min(8, len(domain_terms)))), 3)
    dom_ov = min(1.0, dom_ov)

    # 4-axis Level 1 (full scoop) .. Level 5 (clear airspace)
    if mech_ov >= 0.70 and prob_ov >= 0.60 and ins_ov >= 0.60 and dom_ov >= 0.60:
        entail_level = 5  # full entailment -> collision_level 1
    elif mech_ov >= 0.58 and (prob_ov >= 0.50 or dom_ov >= 0.55):
        entail_level = 4  # high mechanism overlap -> collision_level 2
    elif mech_ov >= 0.40 or (prob_ov >= 0.45 and dom_ov >= 0.48):
        entail_level = 3  # neighbor overlap -> collision_level 3
    elif mech_ov >= 0.25 or prob_ov >= 0.32:
        entail_level = 2  # cross-domain / partial -> collision_level 4
    else:
        entail_level = 1  # clear -> collision_level 5

    collision_level = 6 - entail_level
    entailment_e = round((entail_level - 1) / 4.0, 4)
    return {
        "axis_overlap": {
            "problem": prob_ov,
            "mechanism": mech_ov,
            "insight": ins_ov,
            "domain": dom_ov,
        },
        "entailment_level_1_to_5": entail_level,
        "entailment_score": entailment_e,
        "collision_level_1_to_5": collision_level,
    }


def _aggregate_claimnov(claims_out: list[dict[str, object]]) -> float:
    """Compute ClaimNov rank-discounted novelty score N(P) in [0, 1]."""
    num_sum = 0.0
    den_sum = 0.0
    for cl in claims_out:
        dim = str(cl.get("dimension") or "Methodology")
        w_d = CLAIMNOV_DIM_WEIGHTS.get(dim, 0.2)
        imp = float(cl.get("importance") or 1.0)
        external_scores = sorted(
            [
                float(h.get("entailment_score") or 0.0)
                for h in (cl.get("matched_hits") or [])
                if not h.get("in_upstream_corpus")
            ],
            reverse=True,
        )
        if not external_scores:
            a_c = 0.0
        else:
            disc_num = sum((RANK_DECAY_ALPHA**idx) * sc for idx, sc in enumerate(external_scores))
            disc_den = sum((RANK_DECAY_ALPHA**idx) for idx in range(len(external_scores)))
            a_c = disc_num / disc_den if disc_den > 0 else 0.0
        cl["discounted_coverage_a_c"] = round(a_c, 4)
        num_sum += w_d * imp * a_c
        den_sum += w_d * imp
    if den_sum <= 0.0:
        return 1.0
    return round(max(0.0, min(1.0, 1.0 - (num_sum / den_sum))), 4)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Target evidence research project directory")
    parser.add_argument("--candidates-file", help="Path to candidates.json (default: <project_dir>/exp_plan/candidates.json)")
    parser.add_argument("--cutoff-date", help="Anchor date YYYY-MM-DD (default: upstream metadata cutoff_date or today)")
    parser.add_argument("--recent-months", type=int, default=6, help="Recent preprint/submission window in months (default: 6)")
    parser.add_argument("--broad-months", type=int, default=24, help="Broad archival window in months (default: 24)")
    parser.add_argument("--max-hits-per-claim", type=int, default=6, help="Maximum hits kept per window per claim (default: 6)")
    parser.add_argument("--mailto", help="Contact email for polite OpenAlex/Crossref API pool")
    parser.add_argument("--offline-fixtures", help="JSON fixture file mapping query strings to canned hits for offline tests")
    parser.add_argument("--output", help="Output path (default: <project_dir>/exp_plan/novelty_audit.json)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    exp_dir = project / "exp_plan"
    cand_path = Path(args.candidates_file).expanduser().resolve() if args.candidates_file else (exp_dir / "candidates.json")
    if not cand_path.is_file():
        print(json.dumps({"status": "error", "error": f"Missing candidates file: {cand_path}"}, ensure_ascii=False))
        return 1

    try:
        candidates = json.loads(cand_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "error": f"Invalid candidates JSON: {exc}"}, ensure_ascii=False))
        return 1

    if not isinstance(candidates, list) or not candidates:
        print(json.dumps({"status": "error", "error": "candidates.json must contain a non-empty list of candidates"}, ensure_ascii=False))
        return 1

    cutoff_str = args.cutoff_date
    if not cutoff_str and (project / "metadata.json").is_file():
        try:
            cutoff_str = str(json.loads((project / "metadata.json").read_text(encoding="utf-8")).get("cutoff_date") or "")
        except (OSError, json.JSONDecodeError):
            cutoff_str = ""
    cutoff_dt = _parse_iso_date(cutoff_str) if cutoff_str else date.today()
    recent_start = cutoff_dt - timedelta(days=max(30, args.recent_months * 30))
    broad_end = recent_start - timedelta(days=1)
    broad_start = cutoff_dt - timedelta(days=max(90, args.broad_months * 30))

    offline_map: dict[str, dict[str, list[dict[str, object]]]] | None = None
    if args.offline_fixtures:
        offline_map = json.loads(Path(args.offline_fixtures).read_text(encoding="utf-8"))

    known_keys, known_titles = _build_upstream_index(read_csv_rows(project / "screening.csv"))
    headers = build_default_headers(args.mailto)

    audited_candidates: list[dict[str, object]] = []
    source_warnings: list[str] = []

    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        cid = str(cand.get("candidate_id") or "").strip()
        t_claims = cand.get("typed_claims")
        if not cid or not isinstance(t_claims, list) or not (1 <= len(t_claims) <= 4):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": f"Candidate '{cid or '?'}' must define 1..4 typed_claims",
                    },
                    ensure_ascii=False,
                )
            )
            return 1

        claims_out: list[dict[str, object]] = []
        worst_external_collision = 5

        for cl in t_claims:
            dim = str(cl.get("dimension") or "")
            if dim not in CLAIMNOV_DIM_WEIGHTS:
                print(
                    json.dumps(
                        {
                            "status": "error",
                            "error": f"Candidate '{cid}' claim '{cl.get('claim_id')}' has invalid dimension '{dim}' (allowed: {sorted(CLAIMNOV_DIM_WEIGHTS)})",
                        },
                        ensure_ascii=False,
                    )
                )
                return 1
            queries = [str(q).strip() for q in (cl.get("search_queries") or []) if str(q).strip()]
            if not queries:
                queries = [str(cl.get("statement") or "")]

            seen_claim_papers: set[str] = set()
            matched_hits: list[dict[str, object]] = []
            recent_queried_sources: list[str] = []
            broad_queried_sources: list[str] = []

            for q in queries[:2]:
                if offline_map is not None:
                    q_fix = offline_map.get(q) or offline_map.get("*") or {}
                    rec_hits = list(q_fix.get("recent_0_6m") or [])
                    brd_hits = list(q_fix.get("broad_6_24m") or [])
                    recent_queried_sources.extend(["arXiv(fixture)", "OpenReview(fixture)"])
                    broad_queried_sources.extend(["OpenAlex(fixture)"])
                else:
                    print(f"[novelty_probe] {cid} ({dim}): probing '{q[:60]}'", file=sys.stderr, flush=True)
                    ax_hits, ax_err = search_arxiv_window(
                        q,
                        start_date=recent_start,
                        end_date=cutoff_dt,
                        max_results=args.max_hits_per_claim,
                        headers=headers,
                    )
                    recent_queried_sources.append("arXiv")
                    if ax_err:
                        source_warnings.append(f"{cid} arXiv '{q}': {ax_err}")

                    or_hits, or_err = search_openreview_notes(
                        q,
                        start_date=recent_start,
                        end_date=cutoff_dt,
                        max_results=max(2, args.max_hits_per_claim // 2),
                        headers=headers,
                    )
                    recent_queried_sources.append("OpenReview")
                    if or_err:
                        source_warnings.append(f"{cid} OpenReview '{q}': {or_err}")
                    rec_hits = [*ax_hits, *or_hits]

                    oa_hits, oa_err = search_openalex_window(
                        q,
                        start_date=broad_start,
                        end_date=broad_end,
                        max_results=args.max_hits_per_claim,
                        mailto=args.mailto,
                        headers=headers,
                    )
                    if oa_err:
                        source_warnings.append(f"{cid} OpenAlex '{q}' ({oa_err}) -> Crossref fallback")
                        cr_hits, cr_err = search_crossref_window(
                            q,
                            start_date=broad_start,
                            end_date=broad_end,
                            max_results=args.max_hits_per_claim,
                            mailto=args.mailto,
                            headers=headers,
                        )
                        broad_queried_sources.append("Crossref")
                        if cr_err:
                            source_warnings.append(f"{cid} Crossref '{q}': {cr_err}")
                        brd_hits = cr_hits
                    else:
                        broad_queried_sources.append("OpenAlex")
                        brd_hits = oa_hits

                for win_label, pool in (("recent_0_6m", rec_hits), ("broad_6_24m", brd_hits)):
                    for h in pool:
                        dkey = _dedupe_key(h)
                        if not dkey or dkey in seen_claim_papers:
                            continue
                        seen_claim_papers.add(dkey)
                        nt = normalize_scholarly_text(str(h.get("title") or ""))
                        in_upstream = (dkey in known_keys) or (bool(nt) and nt in known_titles)
                        scored = _score_hit_against_claim(candidate=cand, claim=cl, hit=h)
                        c_lvl = int(scored["collision_level_1_to_5"])
                        if not in_upstream and c_lvl < worst_external_collision:
                            worst_external_collision = c_lvl
                        matched_hits.append(
                            {
                                "window": win_label,
                                "origin_source": h.get("origin_source", ""),
                                "title": h.get("title", ""),
                                "authors": h.get("authors", ""),
                                "year": h.get("year", ""),
                                "published_date": h.get("published_date", ""),
                                "venue": h.get("venue", ""),
                                "doi": h.get("doi", ""),
                                "arxiv_id": h.get("arxiv_id", ""),
                                "openreview_id": h.get("openreview_id", ""),
                                "source_url": h.get("source_url", ""),
                                "in_upstream_corpus": in_upstream,
                                **scored,
                            }
                        )

            matched_hits.sort(key=lambda item: (int(item["collision_level_1_to_5"]), -float(item["entailment_score"])))
            claims_out.append(
                {
                    "claim_id": cl.get("claim_id") or f"{cid}-C{len(claims_out) + 1}",
                    "dimension": dim,
                    "importance": float(cl.get("importance") or 1.0),
                    "statement": cl.get("statement", ""),
                    "queries_run": queries[:2],
                    "recent_window_sources": sorted(set(recent_queried_sources)),
                    "broad_window_sources": sorted(set(broad_queried_sources)),
                    "total_unique_hits": len(matched_hits),
                    "external_new_hits": sum(1 for h in matched_hits if not h["in_upstream_corpus"]),
                    "matched_hits": matched_hits[: max(6, args.max_hits_per_claim * 2)],
                }
            )

        novelty_score = _aggregate_claimnov(claims_out)
        pivot_req = worst_external_collision <= 2
        audited_candidates.append(
            {
                "candidate_id": cid,
                "title": cand.get("title", ""),
                "orthogonality_level": cand.get("orthogonality_level", ""),
                "claimnov_novelty_score": novelty_score,
                "worst_external_collision_level": worst_external_collision,
                "pivot_required": pivot_req,
                "differentiation_note": str(cand.get("differentiation_note") or ""),
                "claims": claims_out,
            }
        )

    report = {
        "project_dir": str(project),
        "protocol": "ClaimNov-v1 + Dual-Window Scoop-Check",
        "cutoff_date": cutoff_dt.isoformat(),
        "windows": {
            "recent_0_6m": {"start": recent_start.isoformat(), "end": cutoff_dt.isoformat(), "targets": ["arXiv", "OpenReview"]},
            "broad_6_24m": {"start": broad_start.isoformat(), "end": broad_end.isoformat(), "targets": ["OpenAlex", "Crossref"]},
        },
        "candidates_audited": len(audited_candidates),
        "warnings": source_warnings[:25],
        "candidates": audited_candidates,
    }

    out_path = Path(args.output).expanduser().resolve() if args.output else (exp_dir / "novelty_audit.json")
    atomic_write_json(out_path, report, project_dir=project, caller="novelty_probe.py")
    record_verification_tool(exp_dir / "exp_metadata.json", "novelty_probe.py")

    summary = {
        "status": "ok",
        "output": str(out_path),
        "cutoff_date": cutoff_dt.isoformat(),
        "candidates": [
            {
                "candidate_id": c["candidate_id"],
                "claimnov_novelty_score": c["claimnov_novelty_score"],
                "worst_external_collision_level": c["worst_external_collision_level"],
                "pivot_required": c["pivot_required"],
            }
            for c in audited_candidates
        ],
        "warnings_count": len(source_warnings),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
