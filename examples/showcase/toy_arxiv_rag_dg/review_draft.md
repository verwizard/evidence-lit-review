# Source-Only Model Selection and Weight Averaging in Domain Generalization: Targeted Evidence Review

## 1. Scope and Questions
This targeted evidence review synthesizes 2022–2026 studies on zero-target checkpoint selection and weight averaging across distribution shifts (cutoff 2026-12-25; 2026 indexing is incomplete, `final_year_complete: false`).

## 2. Methods and Boundaries
We screened 5 public arXiv/conference records from targeted queries (`Q01`), retaining 4 full-text studies (`strong = 4, partial = 0`) and excluding 1 non-empirical note.

### 2.1 AI Assistance and Human Verification Disclosure
Aligned with Cochrane RAISE 2026 and PRISMA-AI transparency guidance, this showcase fixture was compiled with `showcase-fixture-agent` and verified deterministically via `verify_numeric_grounding.py`, `sync_derived.py`, and `review_lint.py` (`human_verification_status: pending`). Human researchers retain final responsibility for eligibility and claims.

## 3. Included Evidence Profile
The 4 kept studies cover ICML [1], NeurIPS [2], WACV [3], and a 2026 DomainBed audit preprint [4].

## 4. Technical Synthesis
In shared pretraining basins, Greedy Soup lifts ImageNet accuracy from 80.38% to 81.03% (+0.65 pp) without extra inference latency while leaving ECE unimproved [1]. Similarly, DiWA improves mean DomainBed accuracy from 65.9% to 67.5% (+1.6 pp) when head weights share linear-probe initialization [2]. However, averaging BatchNorm checkpoints on OfficeHome collapses to 48.36% unless source BN running statistics are recalibrated, which restores accuracy to 62.62% and lowers ECE to 1.95% [4].

## 5. Conflicts and Boundaries
Across 4,500 single-source DG runs, vanilla in-domain validation correlates weakly (-0.20 to 0.22 Spearman rho) with OOD accuracy, whereas disjoint shift-crafted validation (VA+TCV) raises Spearman rho to 0.74 to 0.86 and recovers 98.2% of oracle performance [3]. Conversely, pure source reliability selection collapses to step 0 in 95.6% of runs, and accuracy-constrained AC-NC (60.97% accuracy, 2.36% ECE) trails BN-recalibrated checkpoint-SWAD [4].

## 6. Conclusions
Zero-target DG pipelines should combine disjoint shift-crafted validation (VA+TCV) [3] with BN-recalibrated shared-basin weight averaging [1], [2], [4].

## References

[1] Mitchell Wortsman; Gabriel Ilharco; Samir Yitzhak Gadre; Ludwig Schmidt (2022). Model soups: averaging weights of multiple fine-tuned models improves accuracy without increasing inference time. *International Conference on Machine Learning*. arXiv:2203.05482 (https://arxiv.org/abs/2203.05482)
[2] Alexandre Rame; Matthieu Kirchmeyer; Thibaud Rahier; Matthieu Cord (2022). Diverse Weight Averaging for Out-Of-Distribution Generalization. *Neural Information Processing Systems*. DOI: https://doi.org/10.52202/068431-0786
[3] Nikos Efthymiadis; Giorgos Tolias; Ondrej Chum (2025). Crafting Distribution Shifts for Validation and Training in Single Source Domain Generalization. *IEEE Winter Conference on Applications of Computer Vision*. DOI: https://doi.org/10.1109/wacv61041.2025.00190
[4] Jinshi Liu; Jiahao Li; Pan Liu; Tao Tan (2026). Reliability-Aware Checkpoint Selection for Domain Generalization. *arXiv*. DOI: https://doi.org/10.48550/arXiv.2609.39934
