# ADR-0006: Downstream Release Sequence (`evidence-exp-architect` Before `evidence-related-work`)

- **Status**: Accepted (`v4.0.0`)
- **Context**: Writing a high-impact `Related Work` section (`Swales CARS` Move 2 & Move 3) requires knowing the paper's own locked method boundary and protocol-fair baselines; drafting prose before locking experimental hypotheses forces repeated rewrites.
- **Decision**: Ship `evidence-exp-architect` (Direction C) first in `v4.0.0` to lock hypotheses, anti-scoop novelty boundaries, 48h MVE Go/Kill criteria, and baseline matrices in `exp_plan/`, followed by `evidence-related-work` (Direction A) in `v4.1.0` which auto-ingests locked `exp_plan/` boundaries.
- **Consequences**: Aligns software architecture with the real scientific lifecycle (literature evidence -> falsifiable hypothesis & MVE -> experiments -> positioned manuscript).
