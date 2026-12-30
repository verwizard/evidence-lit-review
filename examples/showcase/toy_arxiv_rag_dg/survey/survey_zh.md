# 域泛化中的无目标源域检查点选择与共享吸引盆权重平均系统综述

### 1. 多维正交分类体系与文献分布

围绕严格零目标域访问条件下的分布外（OOD）泛化后处理机制，本文构建两级主分类树并将全部 4 篇纳入文献 100% 互斥映射至叶节点：叶节点 `L01`（共享吸引盆权重平均，节点密度 $\rho = 0.50$）涵盖模型汤与多样化权重平均 [1], [2]；叶节点 `L02`（无目标源域检查点选择，节点密度 $\rho = 0.50$）涵盖偏移构造验证与可靠性约束选模 [3], [4]。表 1 汇总全部纳入文献的正交对比要素。

| 研究文献 | 主分类叶节点 | 年份与类型 | 核心机制与算子 | 评测数据集与协议 | 关键局限与边界 |
|---|---|---|---|---|---|
| Wortsman [1] | L01 共享吸引盆权重平均 | 2022 (实证基准) | 按留出验证集贪心累加微调权重 | ImageNet 与 5 个分布偏移测试集 | 需共享预训练吸引盆且不改善校准 |
| Rame [2] | L01 共享吸引盆权重平均 | 2022 (理论+实证) | 共享线性探针头初始化与跨运行均匀平均 | DomainBed 五数据集 | 局限于离散分类与温和超参区间 |
| Efthymiadis [3] | L02 无目标源域检查点选择 | 2025 (实证基准) | 不相交偏移构造验证配合两折交叉验证 VA+TCV | Digits/PACS/Camelyon17 (4,500 模型) | 局限于二维离散图像分类 |
| Liu [4] | L02 无目标源域检查点选择 | 2026 (理论+实证) | 源域精度容差可靠性选模 AC-NC 与 BN 重校准审计 | DomainBed (540 次运行) | 预印本，平均增益弱于 BN 重校准平均 |

### 2. 统一符号化综合与跨流派机理对比

在统一记号下，令 $\rho_{\mathrm{rank}}$ 表示源域验证与目标域测试之间的 Spearman 秩相关系数，并以期望校准误差（ECE）度量分布外概率校准质量。在共享吸引盆权重平均分支中，贪心模型汤在保持 $O(1)$ 推理代价下将 ImageNet 准确率由 80.38% 提升至 81.03%（+0.65 百分点），但未降低 ECE [1]；共享线性探针头的 DiWA 将 DomainBed 平均准确率从 65.9% 提升至 67.5%（+1.6 百分点）[2]。但当网络含未冻结 BatchNorm 层时，若省略源域统计量重校准，OfficeHome 权重平均准确率会崩溃至 48.36%，而实施固定源域重校准后可恢复至 62.62% 准确率并将 ECE 压低至 1.95% [4]。

在源域检查点选择分支中，跨 4,500 个单源域泛化模型的评测表明，传统干净源域验证的秩相关性极低（$\rho_{\mathrm{rank}}$ 仅为 -0.20 至 0.22），而与训练增强严格不相交的偏移构造验证（VA+TCV）可将 $\rho_{\mathrm{rank}}$ 恢复至 0.74 至 0.86 并回收 98.2% 的理论最优单模型精度 [3]。相比之下，无约束源域可靠性选模在 95.6% 的运行中退化至训练第 0 步，即便引入源域精度容差的 AC-NC（准确率 60.97%、ECE 2.36%）仍整体落后于经源域 BN 重校准的权重平均 [4]。

### 3. 开放挑战与未来研究展望

现有四项代表性工作全部局限于离散分类基准 [1], [2], [3], [4]，如何在连续几何回归与重尾故障场景下耦合不相交偏移验证筛选与固定源域 BN 重校准权重平均，仍是亟待突破的核心开放方向。

### AI 辅助与人工复核声明

依据 **Cochrane RAISE 2026 / PRISMA-AI** 规范，本示范综述由 `evidence-survey-architect v4.2.0` 基于只读上游证据总线生成，经 `check_taxonomy_coverage.py`、`check_notation_drift.py`、`compile_master_table.py` 与 `survey_lint.py` 核验；当前 `human_verification_status: pending`。

## 参考文献

[1] Wortsman M, Ilharco G, Gadre S Y, et al. Model soups: averaging weights of multiple fine-tuned models improves accuracy without increasing inference time[C/OL]. International Conference on Machine Learning, 2022[2026-12-25]. https://arxiv.org/abs/2203.05482. arXiv:2203.05482.
[2] Rame A, Kirchmeyer M, Rahier T, et al. Diverse Weight Averaging for Out-Of-Distribution Generalization[C/OL]. Neural Information Processing Systems, 2022[2026-12-25]. https://arxiv.org/abs/2205.09739. DOI:10.52202/068431-0786.
[3] Efthymiadis N, Tolias G, Chum O. Crafting Distribution Shifts for Validation and Training in Single Source Domain Generalization[C/OL]. IEEE Winter Conference on Applications of Computer Vision, 2025[2026-12-25]. https://arxiv.org/abs/2409.19774. DOI:10.1109/wacv61041.2025.00190.
[4] Liu J, Li J, Liu P, et al. Reliability-Aware Checkpoint Selection for Domain Generalization[PP/OL]. arXiv, 2026[2026-12-25]. https://arxiv.org/abs/2609.39934. DOI:10.48550/arXiv.2609.39934.
