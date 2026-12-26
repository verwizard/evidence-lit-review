# AGENTS.md — `evidence-research-skills` (`v4.0.0`)

## Skill Routing Boundaries (Strict Orthogonality)
- `skills/evidence-lit-review`: Upstream evidence compiler (multi-source search, snowballing, co-citation, two-stage screening, dual-tier lossless full-text caching, 10-table `v3.0` CSV bus, CNKI/CSTR/Crossref citation checks, 4-tier numeric grounding, `GB/T 7714—2025` / BibTeX sync, `review_lint.py --blind-audit`).
- `skills/evidence-exp-architect`: Downstream research & experiment architect consuming a verified `v3.x` bus read-only into `exp_plan/` (`human_prior.md`, formula/code-anchored orthogonal hypotheses, `ClaimNov` dual-window `0–6m` + `6–24m` anti-scoop check, `>=15s` cooldown + confirm-phrase SHA-256 `gate.py` locks, 5-step 48h MVE preregistration, SHA-256 log-bound `ablation_matrix.csv`, dual-mode English blueprint & Chinese proposal).

## Non-Negotiable Invariants
1. **100% Python stdlib core** (`Python 3.8–3.12`, `python -I` isolated-mode safe, Windows `cp1252` console safe).
2. **SSOT & Vendoring**: Edit shared primitives ONLY in `packages/evidence_core/`; run `python tools/vendor_sync.py` to sync pure-text copies into `skills/*/scripts/_vendor/evidence_core/`.
3. **Manifests**: Edit versions ONLY in `VERSION.json`; run `python tools/sync_manifests.py` to regenerate `plugin.json` and `.claude-plugin/{plugin,marketplace}.json`.
4. **Bus Compatibility**: Upstream `v3.0` 10-table CSV schema (`packages/evidence_core/datapackage_v3.json`) is append-only within `3.x`; downstream skills never mutate upstream CSVs.

## Verification Commands
```bash
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -m unittest discover -s tests -p "test_*.py" -v
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
```
