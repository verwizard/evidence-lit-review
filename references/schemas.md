# Project schemas (v3.0)

`init_review_project.py` creates a normalized 10-table `v3.0` ledger (`schema_version: "3.0"`). `screening.csv` is the **single source of bibliographic truth** (`title`, `authors`, `year`, `venue`, `doi`, `arxiv_id`, `openreview_id`, `source_url`), so `evidence_table.csv` stores only 21 paper-level analytical columns without duplicate bibliographic copying. To upgrade a `v2.x` review folder, run `python scripts/migrate_v2_to_v3.py <old_dir> --output <new_dir>`.

## Source files (populated during search, screening, extraction, and synthesis)

```text
screening.csv:
record_id,study_id,title,authors,year,venue,document_type,doi,arxiv_id,openreview_id,source_url,candidate_source,retrieval_date,version_relation,pass_a_decision,pass_a_reason,pass_b_decision,screening_reason,full_text_status,final_decision

evidence_table.csv:
record_id,ref_no,cite_key,technical_route,research_question,study_type,datasets,method,comparators,outcomes,key_findings,limitations,review_relevance,evidence_strength,evidence_direction,evidence_checked,evidence_locator,methodological_quality,quality_flags,comparison_validity,citable_claim

claim_registry.csv:
claim_id,claim_type,claim,supporting_refs,contradicting_refs,boundary_conditions,confidence,partial_dependency,sensitivity_without_partial,evidence_locators,draft_section

search_log.csv:
search_id,search_mode,search_method,source,query_or_seed,search_date,start_year,end_year,filters,hit_count,records_exported_or_added,stopping_rule_note,notes

comparison_matrix.csv:
comparison_id,ref_a,ref_b,target_outcome,dataset,split_or_design,metric,protocol_or_regime,extra_data_comparable,model_scale_comparable,comparison_validity,reason

conflict_matrix.csv:
conflict_id,question,evidence_for,evidence_against_or_boundary,comparison_validity,likely_heterogeneity,synthesis,confidence

evidence_matrix_by_route.csv:
route_id,technical_route,included_refs,shared_technical_idea,synthesized_evidence,main_metrics,advantages,limitations,applicability_boundary,main_heterogeneity,confidence
```

`bibliometrics.csv` (optional for legacy projects; auto-initialized by `sync_derived.py` with built-in CCF conference tiers and live-enriched via `lit_search.py --enrich-bibliometrics`):

```text
record_id,ref_no,venue,venue_type,journal_impact_factor,impact_factor_year,impact_factor_source,cas_quartile,cas_quartile_year,cas_quartile_source,conference_tier,conference_tier_source,citation_count,citation_source,citation_as_of,bibliometric_status,notes
```

## Deterministic derived files (generated via `scripts/sync_derived.py`)

Run `python scripts/sync_derived.py <project_dir>` after populating source tables and drafting prose. `reference_map.csv` deterministically joins kept bibliographic metadata from `screening.csv` with analytical ratings from `evidence_table.csv`:

```text
reference_map.csv:
ref_no,record_id,study_id,cite_key,title,authors,year,venue,doi,arxiv_id,openreview_id,version_relation,evidence_strength,methodological_quality,source_url

coverage_audit.csv:
dimension,value,n_records,n_keep,n_strong,n_partial,share_keep,flag,notes
```

`sync_derived.py` also updates `candidate_count`, `keep_count`, `exclude_count`, `strong_count`, `partial_count`, and `final_year_complete` in `metadata.json`, emits the Frictionless bus contract `datapackage.json`, syncs baseline rows and CCF tiers in `bibliometrics.csv`, exports `references.bib` (including `eprint` / `archivePrefix = {arXiv}`, `@phdthesis`/`@mastersthesis` theses, and datasets) and `references.csl.json`, and renders the numbered `## 参考文献` / `## References` list in `review_draft.md` (`--bib-style auto|gbt7714-2025|gbt7714-2015|apa`).

## Controlled vocabularies and key column contracts

| File | Column | Allowed values / contract |
| :--- | :--- | :--- |
| `screening.csv` | `doi`, `source_url` | Standard `10.xxxx/...` DOI in `doi`; for Chinese resources carrying only a CSTR persistent identifier, store `https://cstr.cn/...` in `source_url` or `CSTR:<id>` in `doi` (zero extra CSV columns) |
| `screening.csv` | `arxiv_id`, `openreview_id` | Bare arXiv identifier (e.g., `2409.13740` or `cs/0112017`, without `arXiv:` or URL prefix) and bare OpenReview forum ID (e.g., `abcDEF123`) |
| `screening.csv` | `pass_a_decision` | `keep`, `exclude` |
| `screening.csv` | `pass_b_decision` | `keep`, `exclude`, `not_applicable` (use `not_applicable` when already excluded in Pass A) |
| `screening.csv` | `final_decision` | `keep`, `exclude` |
| `screening.csv` | `full_text_status` | `full_text`, `partial_text`, `abstract_only`, `metadata_only`, `not_checked` |
| `screening.csv` | `version_relation` | `independent`, `primary_version`, `preprint_of_published`, `conference_precursor`, `extended_journal_version`, `duplicate` |
| `search_log.csv` | `search_mode` | `targeted`, `systematic` |
| `search_log.csv` | `search_method` | `keyword_search`, `backward_snowball`, `forward_snowball`, `co_citation`, `seed_import`, `manual_seed` |
| `search_log.csv` | `records_exported_or_added` | Comma-separated IDs or ranges matching `screening.csv` (e.g., `R01, R03-R06`, or `none` when a query yielded 0 new unique records) |
| `evidence_table.csv` | `technical_route` | Normalized route key matching a `technical_route` row in `evidence_matrix_by_route.csv` |
| `evidence_table.csv` | `evidence_strength` | `strong` (full-text method + result verified), `partial` (abstract, metadata, or bounded excerpt only) |
| `evidence_table.csv` | `evidence_locator` | Concrete source location (`Sec. 4.2, Table 3, pp. 6–7`); `strong` rows must never cite only `abstract`/`highlights` |
| `evidence_table.csv` | `methodological_quality` | `high`, `moderate`, `low`, `unclear` (also projected into `reference_map.csv`; evaluated independently of `evidence_strength`) |
| `evidence_table.csv` | `evidence_direction` | `supportive`, `mixed`, `contradictory`, `inconclusive`, `neutral` |
| `evidence_table.csv` | `comparison_validity` | `comparable`, `partially_comparable`, `not_comparable` (also used in `comparison_matrix.csv` and `conflict_matrix.csv`) |
| `claim_registry.csv` | `claim_type` | `route`, `comparison`, `conflict`, `boundary`, `limitation`, `coverage`, `safety`, `methodological`, `other` |
| `claim_registry.csv` | `confidence` | `high`, `moderate`, `low` (also used in `conflict_matrix.csv` and `evidence_matrix_by_route.csv`) |
| `claim_registry.csv` | `partial_dependency` | `none`, `low`, `medium`, `high` |
| `claim_registry.csv` | `evidence_locators` | Concrete `[N] locator` pairs (e.g., `[1] Table 2, p. 5; [2] abstract`), never `"See evidence_table.csv"` |
| `comparison_matrix.csv` | `split_or_design`, `protocol_or_regime` | Benchmark split or empirical study design (`train/val/test`, `RCT`, `DiD`) and training/evaluation regime (`zero-shot`, `fine-tuned`, `pre-registered`) |
| `comparison_matrix.csv` | `extra_data_comparable`, `model_scale_comparable` | `yes`, `no`, `partially`, `unclear`, `not_applicable` |
| `bibliometrics.csv` | `venue_type` | `journal`, `conference`, `workshop`, `conference/workshop`, `book_chapter`, `preprint`, `other` |
| `bibliometrics.csv` | `bibliometric_status` | `verified` (all applicable indicators checked), `partial` (e.g., `conference_tier` or `citation_count` verified while JIF/CAS remain unverified), `not_verified`, `not_applicable` |
| `metadata.json` | `ai_assistance_disclosure.human_verification_status` | `pending`, `spot_checked`, `fully_verified` (Cochrane RAISE 2026 / PRISMA-AI transparency disclosure; backward-compatible with legacy `PRISMA-trAIce`) |

Do not infer journal metrics (`journal_impact_factor`, `cas_quartile`) for conference or workshop papers. Citation counts must include `citation_as_of` and `citation_source`.
