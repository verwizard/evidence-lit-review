# ADR-0007: Cooldown + Researcher Phrase/Constraint SHA-256 HITL State Lock (Zero-TOCTOU)

- **Status**: Accepted (`v4.0.0`)
- **Context**: Prompt-only approval reminders are frequently skipped by agents, host-specific hooks are non-portable, and printing a random approval token to `stdout` lets the calling agent read its own tool output and self-approve in the same turn.
- **Decision**: Implement `packages/evidence_core/gate_lock.py` without `stdout` short codes, enforcing three deterministic guards: (1) `>= 15s` cross-turn cooldown between `prepare` and `approve` (`exit 2` on same-turn chaining); (2) non-stub researcher `--confirm-phrase`, `--gpus`, `--max-days`, and `--human-note` (`>= 15` chars) or `--strict-tty` interactive terminal execution, recording `approval_channel`; and (3) zero-TOCTOU `verify_upstream_gates()` reading every bound upstream and stage file once into memory while checking 64-hex SHA-256 digests.
- **Consequences**: Portable, tamper-evident human sovereignty over hypothesis selection and MVE progression across all Agent Skills hosts.
