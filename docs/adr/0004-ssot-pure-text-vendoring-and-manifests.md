# ADR-0004: `packages/evidence_core/` SSOT, Pure-Text `_vendor/` Sync & Dual Manifests

- **Status**: Accepted (`v4.0.0`)
- **Context**: Cross-directory imports (`../../shared/`), symlinks outside a skill directory, and `.pyz` binary archives break single-skill installers (`npx skills`, `gh skill`, web ZIP uploads), Windows checkouts, or security scanners.
- **Decision**: Maintain shared 100% stdlib modules in `packages/evidence_core/` and synchronize pure-text LF-normalized copies into `skills/*/scripts/_vendor/evidence_core/` via `tools/vendor_sync.py` (enforced by `--check` in Tier-0 CI). Generate root Agent Plugins 1.0 `plugin.json` and `.claude-plugin/{plugin,marketplace}.json` (with explicit skill paths) from `VERSION.json` via `tools/sync_manifests.py`.
- **Consequences**: Zero code drift during development and 100% standalone self-containment under `python -I` isolated mode across every installation channel.
