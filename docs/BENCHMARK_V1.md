# Public Regression Benchmark Scorecard v1.0 (`evidence-research-skills v4.2.1`)

This deterministic, zero-API-cost (`\$0`) regression scorecard is generated reproducibly by `python -I tools/run_benchmark.py --papers 100` using 100% Python standard-library harnesses.

## 1. Executive Scorecard

| Suite | Scope | Result | Pass Rate |
|---|---|---|---|
| **Suite 1: 4-Stage Blank-Context Showcase Audit** | `lit -> exp -> rw -> survey` SHA-256 chain & 4-tier grounding | `pass` | `4/4` stages (`0` errors, `0` drifts) |
| **Suite 2: Adversarial Fail-Closed Mutation Traps** | Tamper, cooldown, retraction, strawman, orphan, notation, `FABSCORE` | `pass` | `12/12` (`100.0%` blocked) |
| **Suite 3: Layer-3 `batch_size=1` Crash-Resume Stress** | `100` papers, `HTTP 429`, 1-shot grounding repair, crash at `#46` | `pass` | `100/100` merged (`0` duplicate re-bills) |

## 2. Suite 2 — 12 Deterministic Adversarial Mutation Traps

| Trap ID | Failure Vector | Exit Code | Blocked |
|---|---|---:|---|
| `M01_upstream_1byte_tamper` | 1-byte mutation in screening.csv breaks all downstream SHA-256 locks | `1` | `YES` |
| `M02_gate_cooldown_bypass` | Approving HITL gate <15s after prepare fails closed (exit 2) | `2` | `YES` |
| `M03_stub_confirm_phrase` | Generic confirmation phrase ('ok') blocked by gate_lock | `2` | `YES` |
| `M04_retracted_citation_block` | Retracted record blocked from BibTeX subset compilation | `1` | `YES` |
| `M05_fabricated_latex_metric` | Fabricated 99.41% metric in LaTeX prose caught by 4-tier grounding | `1` | `YES` |
| `M06_unused_chunk_strawman` | Uncited Appendix counter-evidence blocks strawman critique under --strict | `1` | `YES` |
| `M07_orphan_bibtex_entry` | Orphan @article entry in survey.bib caught by survey_lint | `1` | `YES` |
| `M08_taxonomy_unmapped_keep` | Dropping a kept study from paper_taxonomy_map.csv fails 100% coverage | `1` | `YES` |
| `M09_taxonomy_duplicate_primary` | Duplicate primary leaf assignment fails mutual exclusivity | `1` | `YES` |
| `M10_notation_inline_redefinition` | Inline \newcommand in survey.tex blocked by check_notation_drift | `1` | `YES` |
| `M11_notation_use_before_def` | Using registered macro before its introduction section blocked | `1` | `YES` |
| `M12_fabscore_unlogged_ablation` | Populated ablation result without 64-hex log_sha256 blocked | `1` | `YES` |

## 3. Suite 3 — Layer-3 `batch_size=1` Isolation & SQLite Crash-Resume Metrics

| Metric | Observed Value | Invariant Verified |
|---|---:|---|
| Target Corpus Size | `100` | 100-paper multi-batch scale |
| Single-Paper Window (`batch_size`) | `1` | Multi-paper context leak = `False` |
| Verified Before Simulated Outage (`Pass 1`) | `46` | Committed atomically to `api_cache.sqlite3` (WAL) |
| SQLite Cache Hits on Resume (`Pass 2`) | `46` | Duplicate HTTP calls for `#1..#46` = `0` |
| `HTTP 429 Retry-After` Recoveries | `4` | Zero dropped papers under rate limiting |
| Inline 4-Tier Grounding Self-Repairs | `5` | Injected `99.99%` hallucinations repaired pre-cache |
| Final Strict Enum Merge (`evidence_table.csv`) | `100` | Cross-batch drift warnings = `0` |
