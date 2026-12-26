# ADR-0002: Internalized Blank-Context Blind Auditing (`--blind-audit` & `audit_gate.py`)

- **Status**: Accepted (`v4.0.0`)
- **Context**: Generator-verifier isolation requires auditing finished artifacts without inheriting the authoring agent's conversation history, while adding a 5th standalone "audit" skill risks co-installed routing collisions with built-in linters.
- **Decision**: Internalize blank-context auditing directly into each skill's deterministic linter (`review_lint.py --blind-audit` and `exp_plan_lint.py --blind-audit`) and expose the suite-level read-only orchestrator `tools/audit_gate.py` (`--target all|lit|exp --strict`). Blind-audit mode never mutates disk files, emits SHA-256 artifact manifests, and strips rule-evasion hints from findings.
- **Consequences**: 100% standalone auditability when a single skill is installed, plus zero-memory cross-stage SHA-256 continuity checks at the suite level.
