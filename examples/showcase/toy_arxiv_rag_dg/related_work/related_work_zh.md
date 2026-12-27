# 国内外研究现状（`toy_arxiv_rag_dg` — `H01`）

### 1. 共享吸引盆权重平均与归一化统计对齐

在共享预训练吸引盆内对多个微调权重进行平均，能够在保持单模型 $O(1)$ 推理开销的前提下有效降低分布外预测方差 [1], [2]。大规模基准对比表明，贪心模型汤在 ImageNet 上将准确率从单模型最优的 80.38% 提升至 81.03%（+0.65 百分点），而共享线性探针初始化的多样化权重平均（DiWA）将 DomainBed 平均准确率由 65.9% 提高至 67.5%（+1.6 百分点）[1], [2]。然而，权重空间平均高度依赖线性模式连通性与 BatchNorm 统计量一致性：若跳过固定源域 BatchNorm 重校准，OfficeHome 上的 checkpoint-SWAD 准确率会骤降至 48.36%，而补齐源域统计量重校准后即可恢复至 62.62% 准确率与 1.95% ECE [4]。针对上述权重失配与未筛选平均波动问题，本课题 `H01` 方案在执行固定源域 BatchNorm 重校准前引入不相交偏移验证候选筛选机制。

### 2. 无目标域源域检查点选择准则

在严禁接触目标域样本的单源域泛化设定下，传统干净源域验证集与目标域性能几乎不相关（Spearman 相关系数 $\rho$ 仅为 -0.20 至 0.22）[3]。通过构造与训练数据增强严格不相交的偏移验证集（VA+TCV），4,500 组模型的秩相关性大幅跃升至 0.74 至 0.86，并可恢复 98.2% 的单模型 Oracle 精度 [3]。另一方面，无约束源域可靠性选模在 95.6% 的运行中坍缩至训练起点，即便施加源域精度约束的 AC-NC（OfficeHome 准确率 60.97%、ECE 2.36%）仍整体弱于经源域 BN 重校准的权重平均 [4]。不同于将单模型偏移验证与权重平均割裂使用的既有方法，本文 `H01` 框架在严格零目标约束下联合利用不相交偏移筛选与源域 BN 重校准权重平均。

| 研究脉络 | 代表文献 | 核心优势 | 结构性局限 | 本文 `H01` 对比定位 |
|---|---|---|---|---|
| 共享吸引盆权重平均 | [1], [2], [4] | $O(1)$ 推理开销下显著降方差 | 依赖吸引盆连通与源域 BN 重校准 | 先做偏移验证筛池再执行固定源域 BN 重校准 |
| 无目标域源域选模 | [3], [4] | `VA+TCV` 显著提升 OOD 排序相关性 | 单检查点仍留残余方差，纯可靠性易坍缩 | 融合 `VA+TCV` 筛池与权重平均实现方差-排序协同 |

### AI 辅助与人工复核声明

本节依据 **Cochrane RAISE 2026 / PRISMA-AI** 规范由 `evidence-related-work v4.1.0` 基于上游 4 篇无损全文缓存辅助编纂，并经未引片段防稻草人扫描与 `rw_outline.approval.json` 哈希锁核验；当前 `human_verification_status: pending`。

## 参考文献

[1] Wortsman M, Ilharco G, Gadre S Y, et al. Model soups: averaging weights of multiple fine-tuned models improves accuracy without increasing inference time[C/OL]. International Conference on Machine Learning, 2022[2026-12-25]. https://arxiv.org/abs/2203.05482. arXiv:2203.05482.
[2] Rame A, Kirchmeyer M, Rahier T, et al. Diverse Weight Averaging for Out-Of-Distribution Generalization[C/OL]. Neural Information Processing Systems, 2022[2026-12-25]. https://arxiv.org/abs/2205.09739. DOI:10.52202/068431-0786.
[3] Efthymiadis N, Tolias G, Chum O. Crafting Distribution Shifts for Validation and Training in Single Source Domain Generalization[C/OL]. IEEE Winter Conference on Applications of Computer Vision, 2025[2026-12-25]. https://arxiv.org/abs/2409.19774. DOI:10.1109/wacv61041.2025.00190.
[4] Liu J, Li J, Liu P, et al. Reliability-Aware Checkpoint Selection for Domain Generalization[PP/OL]. arXiv, 2026[2026-12-25]. https://arxiv.org/abs/2609.39934. DOI:10.48550/arXiv.2609.39934.
