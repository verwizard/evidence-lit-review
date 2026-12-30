# Map-Reduce Batch Extraction Protocol (v3.3)

Use this protocol whenever a review has **`>= 10` kept studies** (or during an incremental update adding a new cohort of full-text papers). Keep **`5–9`-paper** reviews in a single direct pass without batch overhead. Always calibrate route keys and methodological-quality thresholds on **3–5 representative pilot papers** before launching full batch extraction, and never cite claims from secondary AI summaries.

## Why Map-Reduce prevents mid-review drift, attention competition, and late-batch fatigue

Mixing 15–50+ homogeneous papers sharing identical metric keys (`Baseline`, `F1`, `Recall`, `p-value`) inside a single window triggers severe cross-paper attention competition, splits `technical_route` labels across synonyms, shifts `methodological_quality` scales, and causes later rows in `evidence_table.csv` to become shallower. `scripts/plan_extract_batches.py` breaks extraction into deterministic **3–5 paper** batches (and supports per-paper isolated context in subagents or `--batch-size 1`) while keeping the workflow **100% zero-API-key** across all Agent Skills hosts.

## Step-by-step SOP

### 1. Prepare dual-tier full-text caches

```bash
python "<skill_dir>/scripts/fetch_open_fulltext.py" "<project_dir>" --update-screening-status
```

Each accessible full-text study receives:
- `_fulltext_cache/<record_id>.full.md`: 100% lossless archive (zero section or table truncation);
- `_fulltext_cache/<record_id>.md`: role-adaptive working card (all tables and figure captions intact; `12,000` chars for method/experiment/ablation/limitation sections; `1,800` chars for introduction/related work; `4,000` chars for standard sections).

If a needed subsection in `<record_id>.md` carries a `[truncated ... -> --show-section "<hint>"]` marker, inspect it losslessly before extracting numbers:

```bash
python "<skill_dir>/scripts/fetch_open_fulltext.py" "<project_dir>" --records R20 --show-section "4.3"
```

### 2. Map: Lock route vocabulary and partition into balanced batches

```bash
python "<skill_dir>/scripts/plan_extract_batches.py" "<project_dir>" \
  --plan --batch-size 4 --routes "route-a,route-b,route-c"
```

For incremental updates, add `--unextracted-only` so already-extracted rows remain untouched. The planner stratifies papers by `(document_type, year)` and writes:
- `_batches/batch_plan.json`: backend-agnostic batch task descriptor (`batch_id`, `record_ids`, `brief_path`, `input_cards`, `output_json`, `required_columns`, `enum_constraints`), consumable by host subagents, sequential agent loops, or future external API runners without refactoring;
- `_batches/batch_01_brief.md` .. `batch_NN_brief.md`: self-contained briefs embedding the locked route vocabulary, 4-point quality rubric, card paths, and truncated-section drill-down hints.

### 3. Extract each batch (host-adaptive)

- **Multi-subagent hosts (Antigravity, Claude Code, Codex — zero API key)**: Launch one read-only worker per `batch_NN_brief.md` in parallel (or `--batch-size 1` per-paper clean context for dense quantitative tables to eliminate cross-paper attention competition). Each worker reads ONLY its assigned `_fulltext_cache/<record_id>.md` (plus `--show-section` / `.full.md` when needed) and writes a valid JSON array to `_batches/batch_NN_evidence.json`.
- **Single-agent hosts (Cursor, standard CLI — zero API key)**: Process one `batch_NN_brief.md` at a time, writing `_batches/batch_NN_evidence.json` before moving to the next batch.
- **Optional Layer-3 High-Throughput API Runner (`50–200+` papers)**: When an external or campus LLM endpoint is configured (`OPENAI_API_KEY` / `OPENAI_BASE_URL`, `GEMINI_API_KEY`, or `ANTHROPIC_API_KEY`), preview cache hits and tokens first with `--run-api --dry-run-cost`, then run `plan_extract_batches.py "<project_dir>" --run-api --model "<model_id>" --concurrency 4 --strict-enums` (enforcing `batch_size=1` isolated context, SQLite crash-resume `_batches/api_cache.sqlite3`, and inline numeric-grounding verification).

### 4. Reduce: Upsert into `evidence_table.csv` and audit cross-batch drift

```bash
python "<skill_dir>/scripts/plan_extract_batches.py" "<project_dir>" --merge --strict-enums
```

`--merge` validates and upserts every `batch_NN_evidence.json` through `upsert_records.upsert_table()` and writes `_batches/batch_drift_report.json` auditing five drift axes:
1. **Missing extractions**: kept records absent from `evidence_table.csv` or missing `method`/`key_findings`;
2. **Route vocabulary fragmentation**: unregistered routes outside `locked_routes` and near-duplicate route keys (`SequenceMatcher >= 0.78`);
3. **Cross-batch quality rating skew**: batches of `>= 3` papers rated `100% high` alongside batches rated `0% high`;
4. **Late-batch extraction fatigue**: any batch whose mean analytical depth (`method + key_findings + limitations`) drops below `50%` of the project batch median;
5. **Truncated-section blind citations**: `strong` records whose `evidence_locator` references a section that was truncated in `<record_id>.md`.

### 5. Grounding and global gates

After reconciling any drift findings and drafting synthesis tables plus `review_draft.md`, run numeric grounding and final lint gates:

```bash
python "<skill_dir>/scripts/verify_numeric_grounding.py" "<project_dir>"
python "<skill_dir>/scripts/verify_citations.py" "<project_dir>"
python "<skill_dir>/scripts/sync_derived.py" "<project_dir>" --assign-missing-refs
python "<skill_dir>/scripts/review_lint.py" "<project_dir>" --blind-audit --strict
```
