# Survey Architecture, Taxonomy DAG & Notation Review (`survey_architecture`)

Review the multi-axis orthogonal taxonomy DAG (100% mutually-exclusive primary coverage), unified mathematical notation ledger (`notation.tex`), and cross-page master comparison table contract below. Approving `survey_architecture` only authorizes compiling Survey prose, `longtable` LaTeX, and Word/Markdown files inside `survey/` (zero training or GPU code is executed, and upstream tables plus sibling stages remain strictly read-only).

- **Survey Title (EN)**: Source-Only Checkpoint Selection and Shared-Basin Weight Averaging in Domain Generalization
- **Survey Title (ZH)**: 域泛化中的无目标源域检查点选择与共享吸引盆权重平均系统综述
- **Primary Taxonomy Coverage**: `4/4` (`100.0%`, residual $\tilde{\rho} = 0.0`)
- **Tree Depth / Leaves / Orthogonal Axes**: depth `2`, `2` primary leaves, `2` orthogonal secondary axes

## 1. Primary Taxonomy DAG & Node Densities (`taxonomy_dag.json`)

| Node ID | Parent | Type | Title (EN / ZH) | Count | Density $\rho(n)$ | Assigned Studies |
|---|---|---|---|---:|---:|---|
| `ROOT` | `—` | Branch | Included Corpus / 全部纳入文献 | 4 | `1.0` | — |
| `B01` | `ROOT` | Branch | Zero-Target Post-Training Mechanisms / 零目标域训练后选模与集成机制 | 4 | `1.0` | — |
| `L01` | `B01` | Leaf | Shared-Basin Weight Averaging / 共享吸引盆权重平均 | 2 | `0.5` | R01, R02 |
| `L02` | `B01` | Leaf | Source-Only Checkpoint Selection / 无目标源域检查点选择 | 2 | `0.5` | R03, R04 |

### Orthogonal Secondary Dimensions

- **`comparison_regime`**: `comparable`, `partially_comparable`, `not_comparable`
- **`evidence_tier`**: `strong_high`, `strong_moderate`, `strong_low`, `partial_evidence`

## 2. Unified Mathematical Notation Ledger (`notation_registry.json` -> `notation.tex`)

| Macro | LaTeX Expansion | Semantic Meaning | Unit | Intro Section |
|---|---|---|---|---:|
| `\NodeDensity` | `$\rho$` | Taxonomy node coverage density over included studies | `[0, 1]` | 1 |
| `\RankCorr` | `$\rho_{\mathrm{rank}}$` | Validation-to-OOD Spearman rank correlation | `[-1, 1]` | 2 |
| `\CalErr` | `$\mathrm{ECE}$` | Expected calibration error on unseen target domains | `%` | 2 |

### Cross-Paper Symbol Harmonization

- **`R03`**: `Spearman rho` -> `\RankCorr` (VA+TCV validation-to-test rank correlation)
- **`R04`**: `CwECE / ECE` -> `\CalErr` (Soft-binned calibration error audited on DomainBed)

## 3. Cross-Page Master `longtable` Contract (`master_table_spec.json`)

- **Caption (EN)**: Comprehensive Multi-Axis Comparison of All Included Studies
- **Caption (ZH)**: 纳入研究多维正交分类与方法对比总表

| Column Key | Header (EN) | Header (ZH) | Width (`\textwidth`) |
|---|---|---|---:|
| `study_ref` | Study | 研究文献 | `0.14` |
| `primary_leaf` | Taxonomy Leaf | 主分类叶节点 | `0.13` |
| `paradigm_era` | Year & Type | 年份与类型 | `0.11` |
| `core_operator` | Core Mechanism | 核心机制与算子 | `0.18` |
| `evaluation_regime` | Evaluation Setup | 评测数据集与协议 | `0.14` |
| `key_limitation_tag` | Structural Boundary | 关键局限与边界 | `0.16` |

## 4. Researcher Confirmation

Reply in the next turn with `--choice APPROVE_ARCHITECTURE`, a custom non-generic `--confirm-phrase`, and a brief `--human-note`.
