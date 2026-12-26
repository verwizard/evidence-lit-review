# ADR-0001: Four-Skill Orthogonal Monorepo Ceiling

- **Status**: Accepted (`v4.0.0`)
- **Context**: Empirical Agent Skill benchmarks (`SkillsBench`, `One Skill Too Many`) show that sprawling skill collections degrade host listing budgets and trigger silent co-installed routing preemption (`-19.9` pp usage drop).
- **Decision**: Consolidate the suite in a single flagship Monorepo (`evidence-research-skills`) capped strictly at **at most 4 lifecycle-orthogonal skills**: `evidence-lit-review` (upstream evidence compiler), `evidence-exp-architect` (Direction C, shipped in `v4.0.0`), `evidence-related-work` (Direction A, planned `v4.1.0`), and `evidence-survey-architect` (Direction B, planned `v4.2.0+`). Never publish empty stub skill directories in `plugin.json` or `.claude-plugin/` prior to full implementation.
- **Consequences**: Zero co-installed trigger ambiguity, minimal listing-token overhead across Codex, Antigravity, Claude Code, and Cursor/Grok Build, and unified CI governance.
