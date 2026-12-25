# Evidence Lit Review (`v3.3.1`)

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md"><strong>简体中文</strong></a>
</p>

<p align="center">
  <a href="https://github.com/verwizard/evidence-lit-review/actions/workflows/test.yml"><img src="https://github.com/verwizard/evidence-lit-review/actions/workflows/test.yml/badge.svg" alt="Tests CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.8%E2%80%933.12%20(stdlib--only)-brightgreen.svg" alt="Python 3.8-3.12 stdlib-only">
  <img src="https://img.shields.io/badge/Agent%20Skills-v3.3.1-purple.svg" alt="Agent Skills v3.3.1">
</p>

`evidence-lit-review`（原 `lit-review-v2`）是一个遵循开放 Agent Skills 规范（原生适配 **Codex**，同时兼容 **Antigravity**、**Claude Code**、**Cursor** 等宿主环境）的可追溯证据文献综述 Skill，面向 STEM、人工智能与实证研究深度优化。你提供研究主题和范围要求，Agent 负责多源学术检索、前后向滚雪球与共引拓扑扩展、ARISMA 哨兵集召回校验、预印本自动升版、中英双语双层无损/自适应全文与主表抽提、两阶段筛选、面向 `>= 10` 篇综述的 Map-Reduce 分批防漂移抽取、确定性数字回源核验、综合技术路线与异质性冲突、自动富集会议分级与被引频次、跨 Crossref / OpenAlex / 知网 `doi.org` / CSTR 核验引文真伪与撤稿状态，支持按国家标准 **`GB/T 7714—2025`**（兼容 `2015` 档）渲染参考文献，并按 **Cochrane RAISE 2026 / PRISMA-AI** 规范完成 AI 透明度披露与空白上下文盲审门禁校验。

本仓库全部 **11 个确定性 CLI 工具**坚守 **100% Python 标准库核心零强制第三方依赖**（兼容 Python `3.8–3.12`、`python -I` 隔离执行以及 Windows 编码/文件锁安全原子写；`fetch_open_fulltext.py` 在需要解析纯 PDF 时可自动复用本地已安装的 `pymupdf`/`pypdf`/`pdfplumber`）。

---

## 端到端工具链架构

```mermaid
flowchart LR
    A["init_review_project.py<br/>v3.0 10 表骨架 + AI 披露"] --> B["lit_search.py<br/>OpenAlex / Crossref / arXiv / S2<br/>+ 滚雪球 + --upgrade-preprints"]
    B --> C["screening.csv<br/>唯一书目真源"]
    C --> D["fetch_open_fulltext.py<br/>双层 .full.md + 角色自适应 .md<br/>+ --show-section 按需无损展开"]
    D --> E["plan_extract_batches.py & upsert_records.py<br/>Map-Reduce 分批(>=10) + 跨批漂移审计"]
    E --> F["evidence_table.csv (21 列)<br/>+ 路线 / 对比 / 冲突 / 主张矩阵"]
    F --> G["verify_numeric_grounding.py & verify_citations.py<br/>四级数字回源核验 + 正式 DOI 门禁"]
    G --> H["sync_derived.py & review_lint.py --strict<br/>BibTeX / CSL-JSON / 0 错误 0 告警门禁"]
```

---

## 盲测实证效率演进（`v2.1` → `v3.1`）

以下数据来自零工具名提示、无记忆独立子 Agent 实测日志（含开放全文 + 付费墙期刊混合载体冷启动，以及 `2024–2025` → `2024–2026` 跨会话增量更新压测）：

| 实测指标 | `v2.1` 冷启动（8 篇纳入） | `v3.0-rc` 冷启动（10 篇纳入） | `v3.1` 混合载体盲测（10 篇纳入） | `v3.1` 跨会话增量更新（+4 → 14 篇） |
| :--- | :---: | :---: | :---: | :---: |
| 总工具调用次数 | 94 | 79 | **60**（较 `v2.1` `-36.2%`） | 74（全新会话接手） |
| 网页搜索次数（`search_web`） | 43 | 16 | **3**（较 `v2.1` **`-93.0%`**） | **2** |
| 手写临时 `.py` 抓取/写表脚本 | 多轮手写 | 多轮手写 | **0** | **0** |
| Shell 命令报错次数 | 多次 | 少量 | **0** | **0** |
| 联网引文核验通过率 | 无内置校验 | 16/16 | **10/10**（5/5 正式 DOI 走 Crossref） | **14/14**（7/7 正式 DOI 走 Crossref） |
| 增量更新旧编号 `[1]`–`[10]` 冻结 | — | — | 基线快照 | **10/10 = 100% 冻结**（`[11]`–`[14]` 顺延） |
| `review_lint.py --strict` | — | `0 errors / 0 warnings` | **`0 errors / 0 warnings`** | **`0 errors / 0 warnings`** |

---

## 第一次使用，只需要做两件事

### 1. 安装 Skill

把整个 `evidence-lit-review` 文件夹放入对应智能体的 Skill 目录（若使用 ZIP 压缩包，请解压到名为 `evidence-lit-review` 的文件夹后再放入目标 `skills` 目录）。安装后重新打开会话或刷新 Skill 列表即可。

| Agent 宿主 | 用户级安装路径（Windows / macOS & Linux） | 项目级安装路径（工作区共享） | 调用方式 |
| :--- | :--- | :--- | :--- |
| **Codex** | `%USERPROFILE%\.codex\skills\evidence-lit-review\` / `~/.codex/skills/evidence-lit-review/` | `<workspace>/.agents/skills/evidence-lit-review/` | `$evidence-lit-review` |
| **Antigravity** | `~/.gemini/config/skills/evidence-lit-review/` | `<workspace>/.agents/skills/evidence-lit-review/`（推荐） | 自动路由或直接点名 `evidence-lit-review` |
| **Claude Code** | `%USERPROFILE%\.claude\skills\evidence-lit-review\` / `~/.claude/skills/evidence-lit-review/` | `<workspace>/.claude/skills/evidence-lit-review/` | `/evidence-lit-review` 或自动路由 |
| **Cursor** | `%USERPROFILE%\.cursor\skills\evidence-lit-review\` / `~/.cursor/skills/evidence-lit-review/` | `<workspace>/.cursor/skills/evidence-lit-review/` | 自动路由或直接点名 `evidence-lit-review` |

**通过 Git 安装与更新（以 Codex 为例，其他宿主替换目标路径即可）：**

```powershell
# Windows (PowerShell)
git clone git@github.com:verwizard/evidence-lit-review.git "$env:USERPROFILE\.codex\skills\evidence-lit-review"
git -C "$env:USERPROFILE\.codex\skills\evidence-lit-review" pull
```

```bash
# macOS / Linux (bash / zsh)
git clone git@github.com:verwizard/evidence-lit-review.git "$HOME/.codex/skills/evidence-lit-review"
git -C "$HOME/.codex/skills/evidence-lit-review" pull
```

### 2. 描述你的综述需求

在 Codex 中可通过 `$evidence-lit-review` 调用（在其他智能体中可按技能名或直接描述任务触发；少于 5 篇论文的轻量级引言 `Related Work` 需求会自动采用行内简明回复，不生成冗余空表）：

```text
使用 $evidence-lit-review 做一次定向证据文献综述。

研究主题：<研究主题>
核心问题（2–3 个）：<聚焦的具体科学问题、对照口径或失败分析维度>
时间范围与语种：<起始年份>—<结束年份>；<中英混合，中文输出 / 英文输出>
目标纳入规模与试点：<例如 15–25 篇；先用 3–5 篇哨兵文献校准口径>
必引哨兵文献（可选）：<核心 DOI、CSTR、arXiv/OpenReview ID，用于召回率校验>
已有本地素材（可选）：<本地 PDF 目录、.bib 文件或只读笔记入口>
纳入和排除标准：<可选>
参考文献格式：<auto（中文默认 GB/T 7714-2025，英文默认 APA）| gbt7714-2025 | apa>
保存位置：<可选；不指定时在当前工作区下按主题新建目录>
下游用途（可选）：<例如 Related Work 底稿、开题综述或实验方案设计>
```

---

## 最后会得到什么

Agent 会新建一个独立的 `v3.0` 综述项目文件夹。建议优先查看以下 5 个核心交付物：

1. `review_draft.md`：最终综述正文、Cochrane RAISE 2026 / PRISMA-AI 第 `2.1` 节透明披露声明以及自动渲染的完整编号参考文献表（中文默认 `GB/T 7714—2025`，兼容 `2015` 与英文 `APA`）。
2. `screening.csv`：全项目唯一的书目真源（原生支持 `doi`、`arxiv_id`、`openreview_id` 与零增列 CSTR 识别）及 Pass A / Pass B 两阶段纳排决定与理由。
3. `evidence_table.csv`：精简无重复书目列的 21 列逐篇分析证据表（数据集、方法、对比基线、关键结果、局限、解耦质量评分及具体章节页码定位 `evidence_locator`）。
4. `numeric_grounding_report.json` 与 `citation_verification_report.json`：对照 `_fulltext_cache/*.full.md` 的四级确定性数字回源核验报告，以及联网对照 Crossref / OpenAlex / 知网 `doi.org` / CSTR / arXiv / OpenReview 的双语引文真伪与撤稿核验报告。
5. `review_lint_report.json` 与 `datapackage.json`：表结构、跨表外键、引用覆盖、反敷衍、GRADE 逻辑与 `--strict` / `--blind-audit` 门禁报告，以及项目级 Frictionless 数据契约文件。

配套审计与书目文件：`search_log.csv`、`claim_registry.csv`、`comparison_matrix.csv`、`evidence_matrix_by_route.csv`、`conflict_matrix.csv`、`reference_map.csv`、`coverage_audit.csv`、`bibliometrics.csv`、`missing_fulltext_manifest.csv`（付费墙缺全文 BYOP 提示清单）、`references.bib`、`references.csl.json`、`metadata.json`。

---

## 仓库目录结构

- `SKILL.md`：Agent 执行文献综述的核心工作流规范与开放标准元数据。
- `agents/openai.yaml`：Skill 在 Codex 界面中的显示名称与默认提示语。
- `scripts/init_review_project.py`：创建 `v3.0` 综述项目骨架（支持 `--search-mode`、`--lang auto|zh|en`、`--ai-model` 与 UTF-8 BOM 编码）。
- `scripts/lit_search.py`：零依赖多源检索（OpenAlex / Crossref / arXiv / Semantic Scholar）、前后向引文滚雪球、四级去重、撤稿自动排除、`--upgrade-preprints` 预印本一键升版（支持 `--only-kept` / `--records` / `--dry-run` 与时间窗越界标注）与 `--enrich-bibliometrics` 计量自动富集引擎。
- `scripts/fetch_open_fulltext.py`：双层标准库优先全文与表格抽提工具，同步落盘 100% 无损 `<id>.full.md` 底稿与章节角色自适应 `<id>.md` 工作卡片（高价值方法/实验/消融/局限节 `12k` 字、引言/相关工作 `1.8k` 字、常规节 `4k` 字），支持 `--show-section "<regex>"` 一键无损回读与非 arXiv DOI 官方摘要兜底。
- `scripts/plan_extract_batches.py`：面向 `>= 10` 篇综述的跨宿主 Map-Reduce 分批打包（`--plan`）、一键归并（`--merge`）与 5 项跨批漂移审计工具（`--audit-only`），输出与执行后端解耦的 `_batches/batch_plan.json` 标准任务契约。
- `scripts/upsert_records.py`：面向 10 张 `v3.0` 宽表的 JSON/JSONL/stdin 增量 Upsert 工具，支持主键合并、部分字段补丁、列名拼写拦截、枚举校验与跨平台 UTF-8 BOM 落盘。
- `scripts/sync_derived.py`：确定性生成 `reference_map.csv`、`coverage_audit.csv`、`bibliometrics.csv` 基础分级行、`references.bib`、`references.csl.json` 与正文参考文献表，并支持 `--import-bib` 导入种子 `.bib`。
- `scripts/verify_numeric_grounding.py`：确定性四级数字回源核验器（精确、百分比缩放、四舍五入、局部表/段差值与倍数派生），跨 `evidence_table.csv`、`claim_registry.csv` 与 `review_draft.md` 拦截数字微幻觉。
- `scripts/verify_citations.py`：中英双语正式出版 DOI 优先的跨库引文核验引擎（支持 Crossref / OpenAlex / 知网 `doi.org` / CSTR / arXiv / OpenReview）。
- `scripts/review_lint.py`：结构、词表、跨表一致性、反敷衍、数字回源联动提示、GRADE 降级提示与 Cochrane RAISE 2026 / PRISMA-AI `--strict` / `--blind-audit` 门禁校验。
- `scripts/review_status.py`：30 秒冷启动项目状态 JSON 摘要与 `--doctor` 零成本环境自检工具。
- `scripts/migrate_v2_to_v3.py`：将旧版 `lit-review-v2`（`v2.0`–`v2.2`）项目一键无损迁移至 `v3.0` 结构。
- `scripts/atomic_io.py`、`scripts/datapackage_v3.json`、`scripts/schema.py`：Windows 编码与锁安全原子读写（`.csv` 保留 `utf-8-sig` BOM + `WinError` 退避重试 + `GB18030` 回退解码）、内置 Frictionless 数据总线契约与 10 表 Schema。
- `references/`：工作流红线与降级 SOP（`workflow.md`）、10 表字段与枚举契约（`schemas.md`）、校准微示例（`mini-example.md`）、CLI 参数手册（`scripts-cli.md`）、学术 MCP 协同指南（`mcp-integration.md`）与 Map-Reduce 分批协议（`map-reduce-protocol.md`）。
- `evals/evals.json`：30 组中英双语触发路由评测用例与 4 组端到端执行契约基准。
- `tests/`：脚本功能与离线 Mock 测试（`test_scripts.py`）及包规范一致性自检（`test_skill_spec.py`）。

---

## 可选：在终端手动调用脚本或运行测试

```powershell
$SkillDir = "$env:USERPROFILE\.codex\skills\evidence-lit-review"

# 1. 初始化 v3.0 综述项目
python "$SkillDir\scripts\init_review_project.py" --output "D:\review-project" --topic "your topic" --start-year 2024 --end-year 2026 --ai-model "codex-agent"

# 2. 多源学术检索、引文滚雪球与预印本升版
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --query "your search keywords" --sources openalex,arxiv
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --snowball-from "R01,R02" --direction both
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --upgrade-preprints --mailto "you@example.edu"

# 3. 批量抽取双层全文 (.full.md + 自适应 .md)，>=10 篇启用 Map-Reduce 分批抽取与归并
python "$SkillDir\scripts\fetch_open_fulltext.py" "D:\review-project" --update-screening-status --mailto "you@example.edu"
python "$SkillDir\scripts\plan_extract_batches.py" "D:\review-project" --plan --batch-size 4 --routes "route-a,route-b"
python "$SkillDir\scripts\plan_extract_batches.py" "D:\review-project" --merge --strict-enums

# 4. 运行环境体检、数字回源核验、富集计量指标、同步派生表、核验引文并运行盲审严格门禁
python "$SkillDir\scripts\review_status.py" --doctor
python "$SkillDir\scripts\verify_numeric_grounding.py" "D:\review-project"
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --enrich-bibliometrics --mailto "you@example.edu"
python "$SkillDir\scripts\sync_derived.py" "D:\review-project" --assign-missing-refs --bib-style auto
python "$SkillDir\scripts\verify_citations.py" "D:\review-project" --mailto "you@example.edu"
python "$SkillDir\scripts\review_lint.py" "D:\review-project" --blind-audit --strict
```

在仓库根目录运行全量自动化测试：

```bash
python -m unittest discover -s tests -v
```

---

## 证据与透明度边界

- 定向检索结果称为 `targeted evidence review`（定向证据综述）；除非用户提供完整可复现的系统检索协议与全量导出记录，否则绝不声称 PRISMA 系统综述或数据库穷尽覆盖。
- 论文、真实作者、DOI、`arxiv_id` / `openreview_id`、实验结果和 `evidence_locator` 必须可核查；核验过全文具体章节图表才可标 `strong`，仅核对摘要或元数据必须标 `partial` 并分离 `verified:` 与 `not_verified:`。
- 数据集、划分/研究设计（`split_or_design`）、协议/机制（`protocol_or_regime`）、额外数据或模型规模不一致时，禁止按单一指标强行排名。
- 遵循 Cochrane RAISE 2026 / PRISMA-AI 披露规范记录 AI 辅助环节与已运行核验工具，人工复核完成前如实保持 `human_verification_status: "pending"`（向后兼容存量 `PRISMA-trAIce` 项目）。
