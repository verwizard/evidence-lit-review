| 研究文献 | 主分类叶节点 | 年份与类型 | 核心机制与算子 | 评测数据集与协议 | 关键局限与边界 |
|---|---|---|---|---|---|
| Wortsman [1] | L01 共享吸引盆权重平均 | 2022 (empirical benchmark) | Greedy soup adds checkpoints sorted by held-out validation accuracy only when ave... | ImageNet and 5 distribution-shift test sets | Requires shared pretraining basin and held-out validation selection |
| Rame [2] | L01 共享吸引盆权重平均 | 2022 (theoretical + empirical) | Shared linear-probe head initialization followed by uniform weight averaging acro... | DomainBed (PACS, VLCS, OfficeHome, TerraIncognita, DomainNet) | Evaluated on discrete classification |
| Efthymiadis [3] | L02 无目标源域检查点选择 | 2025 (empirical benchmark) | Validation Augmentation with disjoint synthetic shifts and Two-fold Cross-Validat... | Digits, PACS, Mini-DomainNet, Camelyon17 (4,500 models) | Evaluated on discrete image classification |
| Liu [4] | L02 无目标源域检查点选择 | 2026 (theoretical + empirical) | Accuracy-constrained reliability selection (AC-NC, delta=0.5 pp) audited against... | DomainBed (540 runs across PACS, OfficeHome, TerraIncognita) | Preprint evaluated on classification benchmarks only. |
