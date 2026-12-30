---
name: evidence-lit-review
description: "Builds targeted, evidence-traceable literature reviews (定向证据文献综述) for STEM, AI, and empirical research from topics, seeds, PDFs, or BibTeX. Use when tasks need multi-source search, snowballing, screening, evidence tables, citation/numeric checks, GB/T 7714 or BibTeX export, and Cochrane RAISE disclosure. Do not use for single-paper notes, brief Q&A, meta-analysis pooling, or unprotocolled PRISMA."
license: MIT
compatibility: "Requires Python >= 3.8 (stdlib-only, zero mandatory third-party packages; optional local pypdf/pymupdf for PDFs) for atomic CSV/JSON I/O, OpenAlex/arXiv/Crossref/S2 search, snowballing, co-citation, sentinel recall, dual-tier full-text extraction, Map-Reduce batching, GB/T 7714 and BibTeX sync, CNKI/CSTR citation and numeric checks, status/doctor diagnostics, and blind-audit lint."
metadata:
  version: "4.2.1"
  author: "overwizard ma (@verwizard)"
  short-description: "Evidence-traceable targeted literature reviews"
---

# Evidence Lit Review

Use this skill for a structured evidence review whose claims trace to specific papers and concrete source locations. It supports a new review, a seed-based review (PDFs, DOIs, CSTRs, arXiv/OpenReview IDs, or `.bib`), and an incremental update after a prior search cutoff.

## Invocation

Activate by skill name `evidence-lit-review` (for example `$evidence-lit-review` in Codex, `/evidence-lit-review` where slash skills are supported, or automatic routing in Agent Skills hosts). Always resolve helper scripts relative to this skill's directory rather than assuming the active workspace is the skill root. Run [scripts/review_status.py](scripts/review_status.py) (`<project_dir>` or `--doctor`) for 30-second cold-start orientation or zero-cost environment checks. To upgrade an older `lit-review-v2` (`v2.x`) project folder, run [scripts/migrate_v2_to_v3.py](scripts/migrate_v2_to_v3.py).

## Required boundaries

- Call the result a **targeted evidence review** when candidates come from curated seeds, targeted API/web queries, or selected venues. Do not claim systematic-review coverage, PRISMA counts, or database-exhaustive retrieval unless the user supplies a reproducible systematic-search protocol and its complete export records.
- Never invent a paper, author list, DOI, CSTR, arXiv/OpenReview ID, result, dataset, quotation, or locator, and never cite claims from secondary AI summaries. If only an abstract, metadata page, or partial PDF was checked, label the record `partial` and separate `verified` from `not_verified` content.
- Do not rank results across papers solely because they report the same metric. Check dataset, `split_or_design`, `protocol_or_regime`, extra data, model scale, and compute constraints first.
- Keep `evidence_strength` separate from `methodological_quality`. Record transparent AI assistance and human verification status (`pending`, `spot_checked`, or `fully_verified`) aligned with Cochrane RAISE / PRISMA-AI.

## Workflow

1. Confirm topic, year window, document types, focus, inclusion/exclusion criteria, search mode, cutoff date, output format, optional external extraction LLM preference (host agent default vs. user-selected API via `--run-api`), and project location (ask concise questions first if core scope is missing; default location to a topic-named folder in the active workspace).
2. Initialize the v3 project with [scripts/init_review_project.py](scripts/init_review_project.py) (`--ai-model <model_id>`). Build the deduplicated candidate pool in `screening.csv` and log provenance in `search_log.csv` using [scripts/lit_search.py](scripts/lit_search.py) (`--query` across OpenAlex/arXiv/Crossref/Semantic Scholar, `--snowball-from`, `--co-citation`, `--sentinel-dois`, and `--upgrade-preprints`), host academic MCP tools (see [mcp-integration.md](references/mcp-integration.md)), or `scripts/sync_derived.py --import-bib` (supports UTF-8 and GB18030 `.bib`).
3. Screen candidates in `screening.csv` (the single source of bibliographic truth, including `doi`, `arxiv_id`, and `openreview_id`; keep CSTR PIDs in `source_url` or `CSTR:` prefix without adding columns): Pass A for topical relevance and minimum evidence; Pass B for publication type, method clarity, empirical results, duplicate/preprint version relations, and source checkability. Preserve a reason for every exclusion.
4. Fetch dual-tier open full-text cards (`_fulltext_cache/<id>.full.md` lossless archive + role-adaptive `<id>.md` with `--show-section` drill-down and `missing_fulltext_manifest.csv` for paywalled gaps) via [scripts/fetch_open_fulltext.py](scripts/fetch_open_fulltext.py). Calibrate extraction rubrics on 3–5 pilot papers first. For `>= 10` kept studies (or whenever the user opts into an external LLM), run [scripts/plan_extract_batches.py](scripts/plan_extract_batches.py) `--plan` and offer two extraction backends: (a) **host-agent batching** (zero API key, default) or (b) **optional universal external LLM API** (`--run-api`, supporting any OpenAI-compatible provider such as OpenAI, DeepSeek, Qwen, OpenRouter, or local Ollama/vLLM, plus native Gemini and Anthropic via `--provider`, `--model`, `--base-url`, `--api-key-env`, and `--reasoning-effort`; always preview with `--dry-run-cost` before live calls, which enforce `batch_size=1` isolation, SQLite crash-resume, and inline 4-tier numeric grounding self-repair), then run `--merge` (see [map-reduce-protocol.md](references/map-reduce-protocol.md)). For 5–9 studies, patch CSV tables via [scripts/upsert_records.py](scripts/upsert_records.py). Fill paper-specific rows in the 21-column `evidence_table.csv` with concrete `evidence_locator` anchors (`strong` requires full-text section/page/table/figure locators, never abstract-only).
5. Register synthesis claims in `claim_registry.csv` with concrete locator pairs, boundary conditions, confidence, and claim-specific partial sensitivity. Record protocol-checked comparisons in `comparison_matrix.csv`, normalized routes covering all kept refs in `evidence_matrix_by_route.csv`, and heterogeneity in `conflict_matrix.csv`.
6. Draft `review_draft.md` citing every kept study specifically in prose with plain `[1]`, `[2]` markers (never wrapped in backticks) and include the Cochrane RAISE / PRISMA-AI assistance and human verification disclosure subsection.
7. Run [scripts/verify_numeric_grounding.py](scripts/verify_numeric_grounding.py) against `_fulltext_cache/*.full.md`. When online, run `scripts/lit_search.py <project_dir> --enrich-bibliometrics` and [scripts/verify_citations.py](scripts/verify_citations.py) (cascading Crossref, OpenAlex, `doi.org`, CSTR, arXiv, and OpenReview). Run [scripts/sync_derived.py](scripts/sync_derived.py) (with `--bib-style` supporting `auto`, GB/T 7714, and APA; see [scripts-cli.md](references/scripts-cli.md)) to generate `reference_map.csv`, `coverage_audit.csv`, `bibliometrics.csv`, `datapackage.json`, `references.bib`, `references.csl.json`, `metadata.json` counts, and rendered references, then pass [scripts/review_lint.py](scripts/review_lint.py) (`--strict` and `--blind-audit` in a clean session) with zero errors and warnings.

Read [workflow.md](references/workflow.md) for quality red lines and paywall SOP, [schemas.md](references/schemas.md) for v3 schemas and controlled vocabularies, [mini-example.md](references/mini-example.md) for a two-study calibration example, [scripts-cli.md](references/scripts-cli.md) for CLI flags, [mcp-integration.md](references/mcp-integration.md) for scholarly MCP routing, and [map-reduce-protocol.md](references/map-reduce-protocol.md) for `>= 10`-paper batching. Short inline Related Work requests (<5 papers) do not need CSV files.

## Deliverables

- `metadata.json` (`schema_version: "3.0"` and `ai_assistance_disclosure`), `datapackage.json`, and `search_log.csv`;
- `screening.csv` (single bibliographic source of truth + Pass A/B decisions) and 21-column analytical `evidence_table.csv`;
- `claim_registry.csv`, `comparison_matrix.csv`, `conflict_matrix.csv`, and `evidence_matrix_by_route.csv`;
- Auto-derived `reference_map.csv`, `coverage_audit.csv`, `references.bib`, `references.csl.json`, `bibliometrics.csv`, and optional `missing_fulltext_manifest.csv`;
- `review_draft.md`, `numeric_grounding_report.json`, `citation_verification_report.json` (when verified online), and `review_lint_report.json`.

## Incremental updates

Preserve existing `ref_no` assignments, search/snowball only after the prior `cutoff_date`, append new candidates, and re-run `sync_derived.py`, `verify_citations.py`, and `review_lint.py`. Mark any unconcluded `end_year` (`final_year_complete: false`) as incomplete in metadata and prose.
