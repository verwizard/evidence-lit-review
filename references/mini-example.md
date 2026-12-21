# Minimal Gold Calibration Example (Synthetic, v3.0)

Use this domain-neutral 2-kept + 1-excluded mini-example to calibrate single-source bibliographic inheritance, distinct analytical columns, decoupled quality scoring, concrete locators, and AI transparency disclosure.

## 1. `screening.csv` (Single bibliographic source of truth + Pass A/B separation)

| record_id | study_id | title | authors | year | venue | document_type | doi | arxiv_id | openreview_id | candidate_source | pass_a_decision | pass_b_decision | screening_reason | full_text_status | final_decision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `R01` | `S01` | `Graph Regularization for Pose Benchmarks` | `Lin Chen; Priya Nair` | `2025` | `CVPR` | `conference paper` | `10.1000/cvpr.2025.01` | `2411.01234` | `` | `Q01 OpenAlex API` | `keep` | `keep` | `Peer-reviewed full paper with open PDF and reproducible tables.` | `full_text` | `keep` |
| `R02` | `S02` | `Hardware Validation of Graph Pose Estimation` | `Marco Rossi; Hannah Weber` | `2026` | `IJRR` | `journal paper` | `10.1000/ijrr.2026.02` | `` | `` | `Q02 OpenAlex forward_snowball` | `keep` | `keep` | `Peer-reviewed journal article; abstract accessible, full PDF paywalled.` | `abstract_only` | `keep` |
| `R03` | `S03` | `Preliminary Note on Sensor Calibration` | `Kenji Sato` | `2025` | `arXiv` | `preprint` | `10.48550/arXiv.2502.09999` | `2502.09999` | `` | `Q01 arXiv Atom API` | `keep` | `exclude` | `Preprint-only without peer-reviewed venue version under protocol.` | `full_text` | `exclude` |

*(If a candidate fails topical relevance in Pass A, set `pass_a_decision=exclude`, `pass_b_decision=not_applicable`, and record `pass_a_reason`.)*

## 2. `evidence_table.csv` (21 pure analytical columns—no duplicate bibliographic fields)

Notice how `R01` has `evidence_strength = strong` (open PDF checked) with `methodological_quality = moderate` (synthetic-only benchmark), whereas `R02` has `evidence_strength = partial` (paywalled PDF) with `methodological_quality = high` (rigorous calibrated hardware testbed):

- **`R01` (`ref_no = [1]`, `cite_key = Chen2025`, `technical_route = graph-regularized estimation`)**
  - `datasets`: `SynthBench-10k (8k train / 1k val / 1k test, fixed seed)`
  - `method`: `Dual-branch ResNet-34 encoder with k-NN graph Laplacian regularization trained end-to-end for 60 epochs without external data.`
  - `comparators`: `Vanilla ResNet-34, PointNet++, and classic RANSAC solver on identical SynthBench splits.`
  - `outcomes`: `Mean L2 error (mm), 95th-percentile error (mm), GPU latency (ms)`
  - `key_findings`: `Reduces mean L2 error from 18.4 mm (ResNet-34) to 12.1 mm at 9.2 ms RTX-3090 latency; degrades by 31% under 40% occlusion.`
  - `limitations`: `Evaluated on synthetic renders only; no real-sensor noise or calibration drift tested.`
  - `evidence_strength`: `strong`
  - `evidence_checked`: `Full official PDF checked including architecture, split protocol, main benchmark Table 2, and occlusion ablation Fig. 5.`
  - `evidence_locator`: `Sec. 3.2, Table 2 (p. 6), Fig. 5 (p. 7)`
  - `methodological_quality`: `moderate`
  - `citable_claim`: `Graph Laplacian regularization lowers synthetic benchmark error over CNN baselines with sub-10 ms GPU latency, though severe occlusion and real-sensor transfer remain untested.`

- **`R02` (`ref_no = [2]`, `cite_key = Rossi2026`, `technical_route = graph-regularized estimation`)**
  - `datasets`: `LabRig-Real (1,200 calibrated hardware sequences); split sizes not_verified (paywalled full text)`
  - `method`: `Graph-regularized keypoint estimator coupled with robust M-estimator; optimizer and augmentation details not_verified.`
  - `comparators`: `Single-frame PnP baseline reported in abstract; full baseline list not_verified.`
  - `outcomes`: `Mean translation error (mm), convergence rate (%)`
  - `key_findings`: `Reports 14.8 mm mean translation error and 96.4% convergence on LabRig-Real hardware sequences.`
  - `limitations`: `Full ablation tables, compute hardware latency, and failure-case breakdown are behind paywall.`
  - `evidence_strength`: `partial`
  - `evidence_checked`: `verified: Official DOI metadata, author list, venue, and abstract quantitative summary on LabRig-Real. not_verified: Complete baseline table, split protocol, and latency setup in paywalled body.`
  - `evidence_locator`: `Publisher abstract and highlights page`
  - `methodological_quality`: `high`
  - `citable_claim`: `Bounded abstract evidence indicates graph-regularized estimation reaches 96.4% convergence on calibrated hardware sequences, subject to unverified baseline and split details.`

## 3. `claim_registry.csv` & Cochrane-RAISE / PRISMA-trAIce Disclosure

- `claim_id`: `C01` | `claim_type`: `route` | `supporting_refs`: [1], [2] | `confidence`: `moderate` | `partial_dependency`: `medium`
- `sensitivity_without_partial`: Dropping partial study [2] removes real-hardware feasibility evidence while leaving synthetic benchmark gains [1] intact.
- `evidence_locators`: [1] Table 2 (p. 6), Fig. 5 (p. 7); [2] abstract | `draft_section`: `4`
- *(Formatting note: write numeric citations such as [1], [2] in plain prose without backticks so `review_lint.py` recognizes them as active references.)*
- **Draft Section `2.1` disclosure sentence**:
  `This targeted evidence review used <model_id> with evidence-lit-review deterministic scripts (lit_search.py, sync_derived.py, verify_citations.py, review_lint.py) in alignment with Cochrane-RAISE / PRISMA-trAIce reporting principles; human verification status is tracked in metadata.json (human_verification_status: "pending"), and human researchers retain final accountability for source verification.`
