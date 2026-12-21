# Evidence Lit Review workflow (v3.1)

## Project brief

Capture these fields before searching:

- topic and research questions;
- start and end years plus a cutoff date;
- eligible document types;
- technical focus or a request to infer routes from the candidate set;
- inclusion and exclusion criteria;
- search mode (`targeted` by default);
- output format and optional project location;
- supplied PDFs, DOI/arXiv/OpenReview records, or seed `.bib` references.

The default mode is a **targeted evidence review**. Initialize the project with `scripts/init_review_project.py --ai-model "<model_id>"`, then build the candidate pool deterministically via `scripts/lit_search.py --query ...` (OpenAlex + arXiv + Crossref + optional Semantic Scholar), `--snowball-from ...` (backward references + forward citations), and `--upgrade-preprints` (to resolve published conference/journal editions of recalled arXiv preprints), or `scripts/sync_derived.py --import-bib` for user-supplied `.bib` files (see [references/mcp-integration.md](mcp-integration.md) when academic MCP servers are connected). Record every search or snowball pass in `search_log.csv` with `search_method` and `records_exported_or_added`.

## Two-stage screening (`screening.csv` as single bibliographic source)

`screening.csv` holds the canonical bibliographic identity (`title`, `authors`, `year`, `venue`, `document_type`, `doi`, `arxiv_id`, `openreview_id`, `source_url`) for every candidate—you never re-copy those 7 fields into `evidence_table.csv`:

- **Pass A** evaluates topical relevance and minimum evidence basis. If excluded in Pass A (`pass_a_decision = exclude`), set `pass_b_decision = not_applicable` and record `pass_a_reason`.
- **Pass B** (`pass_a_decision = keep`) checks publication type, year window, method clarity, empirical results, duplicate/preprint version relationships (`version_relation`), retraction status (`lit_search.py` auto-excludes retracted/withdrawn records), and source checkability. Record `screening_reason` whenever `pass_b_decision = exclude`, and set `full_text_status` accurately (`full_text`, `partial_text`, `abstract_only`, `metadata_only`, or `not_checked`).

## Evidence extraction and quality red lines

Before filling `evidence_table.csv`, run `scripts/fetch_open_fulltext.py <project_dir>` (add `--local-pdf-dir` if local PDFs were provided) to cache structured section outlines, Markdown tables, and figure captions in `_fulltext_cache/<record_id>.md`. Prefer `scripts/upsert_records.py <project_dir> --table <csv> --input <rows.json>` to patch `screening.csv`, `evidence_table.csv`, and synthesis matrices with schema/enum validation and UTF-8-BOM encoding rather than ad-hoc CSV writers.

Fill the 21-column `evidence_table.csv` for every `final_decision = keep` record following five mandatory rules:

1. **No cross-row boilerplate**: Record paper-specific `datasets`, `comparators`, `outcomes`, and `limitations`. Never repeat one generic sentence across rows or leave stub tokens (`N/A`, `-`, `See paper`).
2. **Distinct column roles**: Keep `method` (architecture/design and protocol), `key_findings` (quantitative or qualitative outcomes under stated conditions), and `citable_claim` (one bounded synthesis takeaway) distinct.
3. **Strict `strong` locator gate**: Use `strong` only when accessible full-text sections, pages, tables, or figures were inspected, citing concrete anchors in `evidence_locator` (e.g., `Sec. 4.2, Table 3, pp. 6–7`). If only an abstract, highlights box, or metadata page was checked, set `evidence_strength = partial` and write both `verified:` and `not_verified:` blocks in `evidence_checked`:

```text
verified: Official title, venue, and abstract result (mean error 8.9 deg on HIL test).
not_verified: Full ablation table, dataset split sizes, and optimizer schedule.
```

4. **Independent methodological quality (4-point rubric)**: Rate `methodological_quality` (`high`, `moderate`, `low`, `unclear`) independently of `evidence_strength` across (a) evaluation realism, (b) baseline/ablation completeness, (c) split/leakage/design transparency, and (d) uncertainty/limitation reporting.
5. **Normalized route keys**: Match each row's `technical_route` exactly to a `technical_route` row in `evidence_matrix_by_route.csv`.

## Degraded-mode, STEM proceedings, and AI transparency SOP

- **Real author names required**: Never write placeholders like `"Authors listed on official record"` or `"官网作者列表"`. Exclude unverifiable records in Pass B.
- **ML/AI preprints and proceedings (arXiv, OpenReview, PMLR, CVF, ACL)**: Populate `arxiv_id` with the bare identifier (e.g., `2409.13740`) and `openreview_id` with the bare forum ID when applicable. When a peer-reviewed conference paper has no Crossref publisher DOI, leave `doi` blank (`""`), record `openreview_id` / `arxiv_id`, and place the official proceedings URL in `source_url`. Reserve `10.48550/arXiv.*` DOIs strictly for preprint rows.
- **Paywalled full text**: Set `full_text_status = abstract_only` (or `partial_text`) and `evidence_strength = partial`.
- **Cochrane-RAISE / PRISMA-trAIce AI disclosure**: Keep `ai_assistance_disclosure` in `metadata.json` populated (`model_or_agent` non-empty; leave `human_verification_status = "pending"` honestly until a human researcher spot-checks or verifies full texts) and include a concise AI assistance & human verification subsection in Section 2 of `review_draft.md`.

## Synthesis, enrichment, verification, and lint

1. Register synthesis claims in `claim_registry.csv` with concrete `[ref] locator` pairs in `evidence_locators`, `boundary_conditions`, and claim-specific `sensitivity_without_partial`.
2. Ensure every kept reference appears in `evidence_matrix_by_route.csv`, and populate `comparison_matrix.csv` (`split_or_design`, `protocol_or_regime`) and `conflict_matrix.csv`.
3. Write `review_draft.md` citing every kept study specifically in prose using plain `[1]`, `[2]` markers (never wrapped in backticks and never hidden solely inside `>3`-ref ranges).
4. When online, run `scripts/lit_search.py <project_dir> --enrich-bibliometrics` to backfill live OpenAlex citation counts and CCF tiers, and run `scripts/verify_citations.py <project_dir>` to verify DOIs, arXiv/OpenReview records, title fidelity, and retractions.
5. Run `scripts/sync_derived.py <project_dir> --assign-missing-refs` to generate `reference_map.csv`, `coverage_audit.csv`, `bibliometrics.csv` baseline rows, `references.bib`, `references.csl.json`, `metadata.json` counts, and the rendered reference list.
6. Run `scripts/review_lint.py <project_dir>` (add `--strict` to enforce disclosure completeness as a hard gate) and resolve all errors and warnings before delivery.

See [references/mini-example.md](mini-example.md) for a two-study calibration example.

## Example starting prompt

```text
Start a targeted evidence review with evidence-lit-review (in Codex: $evidence-lit-review).

Topic: <topic>
Years: <start-year>–<end-year>
Document types: journal / conference
Focus: <focus, or infer the main technical routes>
Inclusion: directly relevant, clear method, empirical result
Exclusion: review/commentary, duplicate, retracted, no verifiable result
Search mode: targeted
Output format: Markdown

Initialize a v3 project, run lit_search.py (--query and --snowball-from) to build screening.csv and search_log.csv, run two-stage screening, fill paper-specific 21-column evidence_table rows, synthesize routes and conflicts, register claims with concrete locators, include the Cochrane-RAISE / PRISMA-trAIce disclosure, enrich bibliometrics, verify citations, sync derived files, and pass review_lint.py --strict.
```
