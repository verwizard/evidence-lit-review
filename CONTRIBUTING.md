# Contributing to `evidence-research-skills`

Thank you for your interest in contributing to `evidence-research-skills`. Because this repository provides deterministic audit gates for academic research integrity, contributions follow strict engineering and accountability rules.

## 1. Issue-First Policy (Anti-Slop Gate)

- **Non-trivial features, new scripts, or schema changes require an approved GitHub Issue first.** Pull requests adding unrequested skills, bulky prompt templates, or third-party dependencies without a prior Issue discussion will be closed.
- Bug fixes with deterministic regression unit tests are always welcome.

## 2. Architectural Non-Negotiables

1. **100% Python Standard Library Core**: Core scripts in `packages/evidence_core/` and `skills/*/scripts/` must run on Python `3.8–3.12` with zero mandatory third-party packages, under `python -I` isolated mode, and under `PYTHONIOENCODING=cp1252` on Windows.
2. **Necessity Pressure Test**: New lint rules or scripts are accepted only when addressing a concrete, reproducible failure mode that cannot be caught by existing deterministic checks.
3. **SSOT Synchronization**:
   - Edit shared modules only in `packages/evidence_core/`, then run `python tools/vendor_sync.py`.
   - Edit suite versions/manifests only in `VERSION.json`, then run `python tools/sync_manifests.py`.
4. **Skill Compactness**: Each `SKILL.md` must stay `<= 80` lines with a `220–420` character dual-zone `description` (zero `<` or `>` angle brackets, bilingual trigger anchor in the first 160 characters) and single-hop `references/*.md` files (`< 300` lines with top Table of Contents).

## 3. Human Accountability & Tier-0 Verification

Every pull request must state in plain human prose **what failure mode it solves**, **disclose any AI assistance used**, and pass all Tier-0 checks locally before submission:

```bash
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -m unittest discover -s tests -p "test_*.py" -v
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
```
