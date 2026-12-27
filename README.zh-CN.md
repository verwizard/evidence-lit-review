# Evidence Research Skills (`v4.1.0`)

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md"><strong>简体中文</strong></a>
</p>

<p align="center">
  <a href="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml"><img src="https://github.com/verwizard/evidence-research-skills/actions/workflows/test.yml/badge.svg" alt="Tests CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.8%E2%80%933.12%20(stdlib--only)-brightgreen.svg" alt="Python 3.8-3.12 stdlib-only">
  <img src="https://img.shields.io/badge/Agent%20Skills%20%26%20Plugins-v4.1.0-purple.svg" alt="Agent Skills v4.1.0">
</p>

**`evidence-research-skills`**（由 `evidence-lit-review` 演进升级）是一套遵循开放 Agent Skills 与 Agent Plugins 1.0 规范、**核心 100% Python 标准库零强制第三方依赖**的科研反幻觉多技能套件，现已打通**“定向证据编译 → 可证伪实验与开题立项 → CARS 反稻草人双体裁 Related Work / 国内外研究现状”**全闭环，原生适配 **Codex**、**Antigravity**、**Claude Code** 与 **Cursor / Grok Build**，同时支持按需单技能独立安装与整套插件安装。

## 定位与学术伦理边界

- **以确定性真相账本替代提示词祈祷**：所有定量对比对照本地无损全文缓存（`_fulltext_cache/*.full.md`）执行四级确定性数字回源核验（同时支持中文 `[N]` 与英文 LaTeX `\cite{key}`）；中英文引文与撤稿状态跨 `Crossref`、`OpenAlex`、知网 `doi.org`、`CSTR`、`arXiv` 与 `OpenReview` 实网核验；写稿前自动扫描被批评基线的未引用局限/消融/附录片段阻断稻草人攻击；下游阶段通过零 TOCTOU 内存直读 `SHA-256` 门禁锁绑定上游 10 张 `v3.0` CSV 证据表。
- **人类学者主权与合规披露**：全流程默认对齐 **Cochrane RAISE 2026** 与 **PRISMA-AI** 披露规范（未经研究者人工核签前如实保持 `human_verification_status: "pending"`）；立项选向（`exp_gate1`）与相关工作大纲（`rw_outline`）均强制执行跨轮次 `>= 15s` 冷却锁 + 研究者自定确认口令（或 `--strict-tty` 终端直签），杜绝智能体自批自放与无日志编造结果。
- **已知适用边界**：Layer 0 核心工具零第三方包依赖（支持 `Python 3.8–3.12`、`python -I` 隔离模式、Windows Excel `utf-8-sig` 防乱码原子写与 `GB18030` 题录解码）；可选 Layer 1 能力（`pymupdf`/`pypdf`/`pdfplumber`、`pandoc` 原生 OMML `.docx` 与 `pdflatex`/`xelatex` + `bibtex` 沙箱验编）自动探测并在缺失时优雅降级。

---

## 套件技能矩阵（`v4.1.0`）

```mermaid
flowchart LR
    subgraph Up["1. skills/evidence-lit-review（上游文献证据编译器）"]
        L1["lit_search.py / fetch_open_fulltext.py<br/>多源检索 + 共引 + 双层无损全文"] --> L2["10 表 v3.0 证据总线 + verify_numeric_grounding.py<br/>verify_citations.py + review_lint.py --blind-audit"]
    end

    subgraph DownC["2. skills/evidence-exp-architect（方向 C：实验与开题架构师）"]
        C1["human_prior.md + novelty_probe.py<br/>ClaimNov 0-6m + 6-24m 双窗防撞车"] --> C2["gate.py (exp_gate1) + mve_preregistration.md<br/>bind_exp_logs.py + exp_plan_lint.py --strict"]
    end

    subgraph DownA["3. skills/evidence-related-work（方向 A：相关工作编译器）"]
        A1["init_related_work.py + positioning_matrix.csv<br/>前置未引片段防稻草人扫描"] --> A2["gate.py (rw_outline) + compile_bib_subset.py<br/>export_docx_thesis.py + related_work_lint.py --strict"]
    end

    L2 ==>|"只读 SHA-256 总线"| C1
    L2 ==>|"只读 SHA-256 总线"| A1
    C2 -.->|"自动桥接已锁定 Hxx"| A1
```

| 技能名 | 目录路径 | 核心职责 | 明确排除边界（Do Not Use For） |
| :--- | :--- | :--- | :--- |
| **`evidence-lit-review`** | `skills/evidence-lit-review` | 多源学术检索、双向滚雪球、共引扩展、两阶段纳排、双层无损全文抽提、10 表 `v3.0` CSV 证据编译、知网/CSTR/Crossref 核验、四级数字回源、新国标 **`GB/T 7714—2025`** 与 BibTeX 导出 | 单篇论文读书笔记、简短问答、统计元分析合并或无完整检索协议的系统综述声明 |
| **`evidence-exp-architect`** | `skills/evidence-exp-architect` | 只读挂载已核验 `v3.x` 综述目录，构建锚定原文失效定位与源码/公式切入点的正交假设、执行 `ClaimNov` 双时间窗五级防撞车、SHA-256 冷却口令门禁、48 小时 MVE 预注册、日志哈希绑定消融表及中英双模实验/开题方案 | 无上游证据表的凭空脑暴、从零检索文献或纯文字润色 `Related Work` |
| **`evidence-related-work`** | `skills/evidence-related-work` | 只读挂载 `v3.x` 总线（自动桥接已锁定的 `exp_plan/` 边界），构建 `LECTOR` 推理逻辑图与 CARS 定位矩阵，执行前置未引片段防稻草人扫描，产出零孤儿 `.tex/.bib`（支持沙箱 `pdflatex` 验编）与 **`GB/T 7714—2025`** 中文 `.md` + 三线表/OMML `.docx` | 从零检索建库、实验与消融设计或百篇级独立长综述 `longtable` 编译 |

---

## 30 秒离线干跑体验（无需 API Key、零依赖）

克隆仓库后可直接对随仓附带的公开 arXiv 示范包（`examples/showcase/toy_arxiv_rag_dg`，同时覆盖 `lit` + `exp` + `rw` 三阶段全链核验工件）运行空白上下文盲审与全量测试：

```powershell
python tools/vendor_sync.py --check
python tools/sync_manifests.py --check
python -I tools/audit_gate.py examples/showcase/toy_arxiv_rag_dg --target all --strict
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 安装与标准三阶段输入卡

每个技能在 `skills/<skill-name>/scripts/_vendor/evidence_core/` 下均同步携带纯文本标准库内核，**既可按需单独安装任一技能**，也可整仓作为插件安装。

### 方式 A：按需单技能安装（推荐）

```bash
npx skills add verwizard/evidence-research-skills --skill evidence-lit-review
npx skills add verwizard/evidence-research-skills --skill evidence-exp-architect
npx skills add verwizard/evidence-research-skills --skill evidence-related-work
```

或直接将任意 `skills/<skill-name>` 目录复制到目标宿主的 `skills` 目录（如 `%USERPROFILE%\.codex\skills\`、`~/.gemini/config/skills/`、`%USERPROFILE%\.claude\skills\`、`%USERPROFILE%\.cursor\skills\` 或项目级 `<workspace>/.agents/skills/`）。

### 方式 B：标准三阶段输入卡模板

**1. 上游定向证据综述立项卡（`$evidence-lit-review`）：**

```text
使用 $evidence-lit-review 做一次定向证据文献综述。

研究主题：<研究主题>
核心问题（2–3 个）：<聚焦的具体科学问题、对照口径或失败分析维度>
时间范围与语种：<起始年份>—<结束年份>；<中英混合，中文输出 / 英文输出>
目标纳入规模与试点：<例如 15–25 篇；先用 3–5 篇哨兵文献校准口径>
必引哨兵文献（可选）：<核心 DOI、CSTR、arXiv/OpenReview ID，用于召回率校验>
已有本地素材（可选）：<本地 PDF 目录、.bib 文件或只读笔记入口>
参考文献格式：<auto（中文默认 GB/T 7714-2025，英文默认 APA）| gbt7714-2025 | apa>
保存位置：<project_dir>
下游用途：为 $evidence-exp-architect 与 $evidence-related-work 提供只读黄金证据总线
```

**2. 下游可证伪实验与开题技术路线立项卡（`$evidence-exp-architect`）：**

```text
基于已核验的综述目录 <project_dir> 调用 $evidence-exp-architect 设计实验与开题方案。

输出模式：<both | latex-paper | zh-thesis>
个人初步直觉：<2–3 句你怀疑的失败机理或优先切入方向>
已收束/不重走的历史路线：<已证伪或暂缓的路线，防止重复立项>
算力与周期约束：<例如单卡 RTX 4060 Ti 16GB，总新增预算 <=180 GPU 小时，60 天内完成>
请在完成双时间窗 ClaimNov 防撞车检索与 gate.py prepare 后暂停，等待我输入确认口令拍板 Gate 1。
```

**3. 反稻草人双体裁 Related Work / 国内外研究现状立项卡（`$evidence-related-work`）：**

```text
基于已核验的综述目录 <project_dir> 调用 $evidence-related-work 编译相关工作与国内外研究现状。

输出模式：<both | latex-paper | zh-thesis>
是否桥接 exp_plan：<是（自动继承已锁定 Hxx 边界）| 否（独立填写方法简介）>
英文 LaTeX 选项：<标准 \cite{key} 可嵌入片段 + --emit-standalone --compile-check>
中文学位论文选项：<GB/T 7714-2025 参考文献 + export_docx_thesis.py --verify-xml 导出三线表/OMML Word>
请先完成前置未引片段防稻草人扫描并在 rw_outline 门禁处暂停，等待我输入确认口令解锁写作。
```

---

## 仓库目录与全量 21 个 CLI 工具清单

- `VERSION.json`、`plugin.json`、`.claude-plugin/{plugin,marketplace}.json`：全仓唯一版本真源与双生态插件清单。
- `AGENTS.md`、`CLAUDE.md`、`CITATION.cff`、`CONTRIBUTING.md`、`docs/ARCHITECTURE.md`、`docs/adr/0001..0010-*.md`：`< 2 KB` 极简路由路标、学术软件引用元数据、`Issue-First` 贡献准入制与 10 篇架构决策记录。
- `packages/evidence_core/`：100% Python 标准库公共内核真源（`atomic_io.py`、`bibtex_utils.py`、`bus_schema.py`、`datapackage_v3.json`、`gate_lock.py`、`gbt7714.py`、`numeric_grounding.py`、`scholarly_api.py`）。
- `tools/`：`vendor_sync.py`（纯文本 `_vendor` 同步与零漂移校验）、`sync_manifests.py`（双清单生成与版本同步核验）、`audit_gate.py`（三阶段跨技能空白上下文只读盲审总入口）。
- `skills/evidence-lit-review/`（11 个确定性 CLI 脚本）：
  - `skills/evidence-lit-review/scripts/init_review_project.py`
  - `skills/evidence-lit-review/scripts/review_status.py`
  - `skills/evidence-lit-review/scripts/lit_search.py`
  - `skills/evidence-lit-review/scripts/fetch_open_fulltext.py`
  - `skills/evidence-lit-review/scripts/plan_extract_batches.py`
  - `skills/evidence-lit-review/scripts/upsert_records.py`
  - `skills/evidence-lit-review/scripts/sync_derived.py`
  - `skills/evidence-lit-review/scripts/verify_numeric_grounding.py`
  - `skills/evidence-lit-review/scripts/verify_citations.py`
  - `skills/evidence-lit-review/scripts/review_lint.py`
  - `skills/evidence-lit-review/scripts/migrate_v2_to_v3.py`
- `skills/evidence-exp-architect/`（5 个确定性 CLI 脚本）：
  - `skills/evidence-exp-architect/scripts/init_exp_plan.py`
  - `skills/evidence-exp-architect/scripts/novelty_probe.py`
  - `skills/evidence-exp-architect/scripts/gate.py`
  - `skills/evidence-exp-architect/scripts/bind_exp_logs.py`
  - `skills/evidence-exp-architect/scripts/exp_plan_lint.py`
- `skills/evidence-related-work/`（5 个确定性 CLI 脚本）：
  - `skills/evidence-related-work/scripts/init_related_work.py`
  - `skills/evidence-related-work/scripts/gate.py`
  - `skills/evidence-related-work/scripts/compile_bib_subset.py`
  - `skills/evidence-related-work/scripts/export_docx_thesis.py`
  - `skills/evidence-related-work/scripts/related_work_lint.py`
- `examples/showcase/toy_arxiv_rag_dg/`：`< 150 KB` 公开 arXiv 离线可复现示范项目（覆盖三技能全链产物）。
- `evals/` 与 `tests/`：按技能隔离的 30 题双语路由评测集（`evals/<skill>/evals.json`）及 Tier-0 契约、功能与变异门禁测试集（`tests/_meta/`、`tests/test_lit_review_scripts.py`、`tests/test_exp_architect.py`、`tests/test_related_work.py`）。
