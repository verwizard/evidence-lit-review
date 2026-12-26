# ADR-0008: First-Class Dual-Genre Output (`latex-paper` & `zh-thesis` with `GB/T 7714—2025`)

- **Status**: Accepted (`v4.0.0`)
- **Context**: Bilingual research teams require both international English journal/conference blueprints (LaTeX/BibTeX/APA) and Chinese graduate thesis proposals or opening reports adhering to the national bibliography standard `GB/T 7714—2025`.
- **Decision**: Support `--mode latex-paper|zh-thesis|both` across downstream planning and writing skills, sharing `packages/evidence_core/gbt7714.py` (`GB/T 7714—2025` default with `2015` compatibility profile, published-venue `[J/OL]`/`[C/OL]` precedence over `arxiv_id`, Title Case foreign surnames, and online-only citation dates).
- **Consequences**: One verified evidence bus serves both international peer-reviewed publications and Chinese degree milestones without duplicate data entry.
