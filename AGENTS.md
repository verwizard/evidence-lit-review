# AGENTS.md — `evidence-research-skills` (`v4.2.0`)

## Skill Routing Boundaries (Strict 4-Skill Orthogonality)
- `skills/evidence-lit-review`: Upstream evidence compiler (multi-source search, snowballing, co-citation, screening, lossless `.full.md` cache, optional Layer-3 `batch_size=1` `--run-api` SQLite runner, 10-table `v3.0` CSV bus, CNKI/CSTR/Crossref check, 4-tier numeric grounding, `GB/T 7714—2025`, `review_lint.py --blind-audit`).
- `skills/evidence-exp-architect`: Downstream experiment architect (`exp_plan/`): `human_prior.md`, orthogonal hypotheses, `ClaimNov` dual-window anti-scoop check, `>=15s` cooldown SHA-256 `gate.py`, 48h MVE preregistration, SHA-256 log-bound `ablation_matrix.csv`, dual-genre proposal.
- `skills/evidence-related-work`: Downstream Related Work compiler (`related_work/`): bridges `exp_plan/`, builds `LECTOR` graph & CARS `positioning_matrix.csv`, runs Unused-Chunk Anti-Strawman scan, locks `rw_outline`, compiles zero-orphan `.tex/.bib` + `GB/T 7714—2025` `.md`/`.docx`.
- `skills/evidence-survey-architect`: Downstream Survey compiler (`survey/`): 100%-coverage `TaxoAdapt` multi-axis DAG, `notation.tex` drift ledger, `survey_architecture` gate, atomic cross-page LaTeX `longtable`, and dual-genre Survey `.tex/.bib` & `.md`/`.docx`.

## Non-Negotiable Invariants
1. **100% Python stdlib core** (`Python 3.8–3.12`, `python -I` isolated-mode safe, Windows `cp1252` safe).
2. **SSOT & Vendoring**: Edit shared modules ONLY in `packages/evidence_core/`; run `python tools/vendor_sync.py`.
3. **Manifests**: Edit versions ONLY in `VERSION.json`; run `python tools/sync_manifests.py`.
4. **Read-Only Bus**: Upstream `v3.0` 10-table CSV bus is strictly read-only to all downstream skills.

## Verification Commands
```bash
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -m unittest discover -s tests -p "test_*.py" -v
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
```
