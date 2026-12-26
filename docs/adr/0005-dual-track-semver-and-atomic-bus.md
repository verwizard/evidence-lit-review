# ADR-0005: Dual-Track SemVer & Windows-Safe Encoding-Aware File-System Bus

- **Status**: Accepted (`v4.0.0`)
- **Context**: Coupling skill release versions to CSV data-bus versions breaks backward compatibility on existing research folders, while naive writes corrupt Chinese CSVs in Windows Excel or fail on transient file locks.
- **Decision**: Decouple Skill Suite SemVer (`VERSION.json` `4.0.0`) from Data Bus SemVer (`datapackage_v3.json` `bus_schema_version: "3.0"`, compatible across `>=3.0,<4.0`, append-only within `3.x`). Downstream skills consume upstream 10 CSV tables strictly read-only and isolate outputs in `exp_plan/`, `related_work/`, and `survey/`. Enforce 4-stage atomic writes (`tmp -> flush/fsync -> SHA-256 readback -> os.replace` with Windows `PermissionError` backoff) keeping `utf-8-sig` BOM on `.csv` and BOM-free `utf-8` on JSON/Markdown/BibTeX.
- **Consequences**: Any `v3.0+` literature review folder mounts directly into `v4.x` downstream skills without manual migration or encoding corruption.
