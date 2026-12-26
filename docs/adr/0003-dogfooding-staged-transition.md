# ADR-0003: Dogfooding-First Staged Transition (`v3.3.x` -> Real Corpus -> `v4.0.0`)

- **Status**: Accepted (`v4.0.0`)
- **Context**: Prematurely splitting an active single-skill repository into a Monorepo before hardening bilingual citation checks, atomic I/O, and real research dogfooding causes double refactoring across directories.
- **Decision**: Harden the upstream compiler first (`v3.3.0`/`v3.3.1`), validate it end-to-end on a real graduate research corpus, and then reorganize into `skills/*` for `v4.0.0` while validating `evidence-exp-architect` on that same verified corpus before tagging `v4.0.0` and renaming the GitHub repository (relying on GitHub's automatic 301 redirect).
- **Consequences**: Every architectural seam is battle-tested on real scientific corpora prior to release.
