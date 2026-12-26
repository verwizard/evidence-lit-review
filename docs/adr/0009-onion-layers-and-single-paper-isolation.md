# ADR-0009: Onion Four-Layer Dependency Isolation & Single-Paper Context Firewall

- **Status**: Accepted (`v4.0.0`)
- **Context**: Bundling heavy third-party frameworks (`pydantic`, `LiteLLM`, PDF OCR stacks) into the core breaks zero-setup portability, while stuffing multiple homogeneous papers into a single extraction prompt causes severe cross-paper attention competition.
- **Decision**: Keep Layer 0 100% Python stdlib with zero mandatory external packages and zero external API keys; isolate optional local PDF engines/Pandoc/LaTeX in Layer 1, optional scholarly MCP/Zotero connectors in Layer 2, and future (`v4.2.0+`) `batch_size=1` single-paper SQLite-cached HTTP batch runners in Layer 3.
- **Consequences**: 30-second zero-install startup everywhere, immune to third-party API churn and multi-paper prompt cross-contamination.
