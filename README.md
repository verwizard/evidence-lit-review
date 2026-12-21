# Evidence Lit Review (`v3.1.0`)

`evidence-lit-review`（原 `lit-review-v2`）是一个遵循开放 Agent Skills 规范（原生适配 Codex，同时兼容 Antigravity、Claude Code、Cursor 等宿主环境）的可追溯证据文献综述 Skill，面向 STEM、人工智能与实证研究深度优化。你提供研究主题和范围要求，Agent 负责多源学术检索与前后向引文滚雪球、预印本自动升版、开放全文与主表结构化抽提、两阶段筛选、安全增量写入 21 列分析证据表、综合技术路线与异质性冲突、自动富集会议分级与被引频次、核验引文真伪与撤稿状态，并按 Cochrane-RAISE / PRISMA-trAIce 规范完成 AI 透明度披露与一致性门禁校验。

本仓库全部 8 个 CLI 工具坚守 **100% Python 标准库核心零强制第三方依赖**（兼容 Python `3.8–3.12` 以及 Windows / macOS / Linux；`fetch_open_fulltext.py` 在需要解析纯 PDF 时可自动复用本地已安装的 `pymupdf`/`pypdf`/`pdfplumber`）。

## 第一次使用，只需要做两件事

### 1. 安装 Skill

把整个 `evidence-lit-review` 文件夹放入对应智能体的 Skill 目录（若使用 ZIP 压缩包，请解压到名为 `evidence-lit-review` 的文件夹后再放入目标 `skills` 目录）。安装后重新打开会话或刷新 Skill 列表即可。

#### 多 Agent 平台安装路径速查表

| Agent 宿主 | 用户级安装路径（Windows / macOS & Linux） | 项目级安装路径（工作区共享） | 调用方式 |
| :--- | :--- | :--- | :--- |
| **Codex** | `%USERPROFILE%\.codex\skills\evidence-lit-review\` / `~/.codex/skills/evidence-lit-review/` | `<workspace>/.agents/skills/evidence-lit-review/` | `$evidence-lit-review` |
| **Antigravity** | `~/.gemini/config/skills/evidence-lit-review/`（或经 `skills.json` 注册） | `<workspace>/.agents/skills/evidence-lit-review/`（推荐） | 自动路由或直接点名 `evidence-lit-review` |
| **Claude Code** | `%USERPROFILE%\.claude\skills\evidence-lit-review\` / `~/.claude/skills/evidence-lit-review/` | `<workspace>/.claude/skills/evidence-lit-review/` | `/evidence-lit-review` 或自动路由 |
| **Cursor** | `%USERPROFILE%\.cursor\skills\evidence-lit-review\` / `~/.cursor/skills/evidence-lit-review/` | `<workspace>/.cursor/skills/evidence-lit-review/` 或 `.agents/skills/evidence-lit-review/` | 自动路由或直接点名 `evidence-lit-review` |

#### 通过 Git 安装与更新（以 Codex 为例，其他宿主替换目标路径即可）

**Windows（PowerShell）**：

```powershell
# 安装（SSH 或 HTTPS 均可）
git clone git@github.com:verwizard/evidence-lit-review.git "$env:USERPROFILE\.codex\skills\evidence-lit-review"

# 后续更新
git -C "$env:USERPROFILE\.codex\skills\evidence-lit-review" pull
```

**macOS / Linux（bash / zsh）**：

```bash
# 安装
git clone git@github.com:verwizard/evidence-lit-review.git "$HOME/.codex/skills/evidence-lit-review"

# 后续更新
git -C "$HOME/.codex/skills/evidence-lit-review" pull
```

Skill 安装目录只存放通用指令与脚本；每次综述产生的 `review_draft.md`、CSV 账本和核验报告均保存在独立的综述项目目录中。

### 2. 描述你的综述需求

在 Codex 中可通过 `$evidence-lit-review` 调用（在其他智能体中可按技能名或直接描述任务触发；少于 5 篇论文的轻量级引言 `Related Work` 需求会自动采用行内简明回复，不生成冗余空表）：

```text
使用 $evidence-lit-review 做一次文献综述。

研究主题：<研究主题>
时间范围：<起始年份>—<结束年份>
重点方向：<技术路线或关注焦点，可选>
已有 PDF、DOI、arXiv/OpenReview 或 .bib 文件：<如有请提供路径或列表>
纳入和排除标准：<可选>
输出格式：Markdown
保存位置：<可选；不指定时在当前工作区下按主题新建目录>
```

如果核心范围信息缺失，Skill 会先简明追问主题、年份窗口、文献类型与纳排边界后再启动项目构建。

## 最后会得到什么

Agent 会新建一个独立的 `v3.0` 综述项目文件夹。建议优先查看以下 5 个核心交付物：

1. `review_draft.md`：最终综述正文、Cochrane-RAISE / PRISMA-trAIce 透明披露声明以及自动渲染的完整编号参考文献表。
2. `screening.csv`：全项目唯一的书目真源（原生支持 `doi`、`arxiv_id`、`openreview_id`）及 Pass A / Pass B 两阶段纳排决定与理由。
3. `evidence_table.csv`：精简无重复书目列的 21 列逐篇分析证据表（数据集、方法、对比基线、关键结果、局限、解耦质量评分及具体章节页码定位 `evidence_locator`）。
4. `citation_verification_report.json`：联网对照 Crossref / OpenAlex / arXiv / OpenReview 的引文真伪、标题相似度（拦截嵌合体伪造引文）与撤稿核验报告。
5. `review_lint_report.json`：表结构、跨表外键、引用覆盖、反样板化与 AI 透明度披露门禁报告。

用于深度溯源审计、文献管理软件互通与增量更新的配套文件包括：

- `search_log.csv`：记录每次关键词检索、前后向引文滚雪球（`backward_snowball` / `forward_snowball`）或 `.bib` 种子导入的来源、命中数与入库记录编号。
- `claim_registry.csv`：核心综述命题、支持/反例文献、具体 `[N] locator` 定位与部分证据敏感性分析。
- `comparison_matrix.csv`、`evidence_matrix_by_route.csv` 与 `conflict_matrix.csv`：协议可比性矩阵（`split_or_design` / `protocol_or_regime`）、归一化技术路线综合表与异质性冲突矩阵。
- `reference_map.csv` 与 `coverage_audit.csv`：由脚本确定性生成的关联编号视图及年份、载体与证据强度覆盖统计。
- `bibliometrics.csv`：由脚本自动匹配内置 CCF 会议分级并经 OpenAlex 实时富集的被引频次及采集日期（`citation_as_of`）。
- `references.bib` 与 `references.csl.json`：支持 LaTeX / Overleaf / Zotero / Pandoc 一键导入的标准书目导出文件（原生保留 `eprint` / `arXiv` 字段）。
- `metadata.json`：研究范围、截止日期、`schema_version: "3.0"`、汇总计数及 `ai_assistance_disclosure` 审计记录。

## 仓库目录结构

- `SKILL.md`：Agent 执行文献综述的核心工作流规范与开放标准元数据。
- `agents/openai.yaml`：Skill 在 Codex 界面中的显示名称与默认提示语。
- `scripts/init_review_project.py`：创建 `v3.0` 综述项目骨架（支持 `--search-mode`、`--lang auto|zh|en`、`--ai-model` 与 UTF-8 BOM 编码）。
- `scripts/lit_search.py`：零依赖多源检索（OpenAlex / Crossref / arXiv / Semantic Scholar）、前后向引文滚雪球、四级去重、撤稿自动排除、`--upgrade-preprints` 预印本一键升版正式版与 `--enrich-bibliometrics` 计量自动富集引擎。
- `scripts/fetch_open_fulltext.py`：标准库优先的开放全文抓取与结构化表格抽提工具（零依赖解析 `arxiv.org/html/` 章节大纲与 Markdown 主表，可选本地 `pymupdf`/`pypdf`/`pdfplumber` 兼容 ACL/PMLR/OpenReview 与本地 PDF）。
- `scripts/upsert_records.py`：面向 10 张 `v3.0` 宽表的 JSON/JSONL 增量 Upsert 工具，支持主键合并、部分字段补丁、列名拼写拦截、枚举校验与跨平台 UTF-8 BOM 落盘。
- `scripts/sync_derived.py`：确定性生成 `reference_map.csv`、`coverage_audit.csv`、`bibliometrics.csv` 基础分级行、`references.bib`、`references.csl.json` 与正文参考文献表，并支持 `--import-bib` 导入种子 `.bib`。
- `scripts/verify_citations.py`：级联查询 Crossref / OpenAlex / arXiv / OpenReview 核验正式出版 DOI 与引文真实性及撤稿状态。
- `scripts/review_lint.py`：结构、词表、跨表一致性、反敷衍与 Cochrane-RAISE / PRISMA-trAIce 披露校验（支持 `--strict` 严格门禁）。
- `scripts/migrate_v2_to_v3.py`：将旧版 `lit-review-v2`（`v2.0`–`v2.2`）项目一键无损迁移至 `v3.0` 结构。
- `scripts/schema.py`：统一定义 `v3.0` 10 表 Schema、受控枚举词表、CCF 分级规则与披露辅助函数。
- `references/`：工作流红线与降级 SOP（`workflow.md`）、10 表字段与枚举契约（`schemas.md`）、校准微示例（`mini-example.md`）、CLI 参数手册（`scripts-cli.md`）与学术 MCP 协同指南（`mcp-integration.md`）。
- `evals/evals.json`：30 组中英双语触发路由评测用例与 4 组端到端执行契约基准。
- `tests/`：脚本功能与离线 Mock 测试（`test_scripts.py`）及包规范一致性自检（`test_skill_spec.py`）。

## 可选：在终端手动调用脚本或迁移旧项目

**Windows（PowerShell）**：

```powershell
$SkillDir = "$env:USERPROFILE\.codex\skills\evidence-lit-review"

# 1. 初始化 v3.0 综述项目
python "$SkillDir\scripts\init_review_project.py" `
  --output "D:\review-project" `
  --topic "your topic" `
  --start-year <start-year> `
  --end-year <end-year> `
  --ai-model "codex-agent"

# 2. 多源学术检索、引文滚雪球与预印本升版（或使用 sync_derived.py --import-bib 导入已有 .bib）
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --query "your search keywords" --sources openalex,arxiv
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --snowball-from "R01,R02" --direction both
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --upgrade-preprints --mailto "you@example.edu"

# 3. 批量抽取开放全文与 Markdown 主表，并通过 JSON 安全写入宽表
python "$SkillDir\scripts\fetch_open_fulltext.py" "D:\review-project" --update-screening-status
python "$SkillDir\scripts\upsert_records.py" "D:\review-project" --table evidence_table.csv --input "D:\review-project\batch.json" --strict-enums

# 4. 完成筛选、证据提取与正文撰写后：自动富集计量指标、同步派生表、核验引文并运行严格 lint
python "$SkillDir\scripts\lit_search.py" "D:\review-project" --enrich-bibliometrics --mailto "you@example.edu"
python "$SkillDir\scripts\sync_derived.py" "D:\review-project" --assign-missing-refs
python "$SkillDir\scripts\verify_citations.py" "D:\review-project" --mailto "you@example.edu"
python "$SkillDir\scripts\review_lint.py" "D:\review-project" --strict

# 附：将旧版 lit-review-v2 (v2.x) 项目无损升级到 v3.0
python "$SkillDir\scripts\migrate_v2_to_v3.py" "D:\old-v2-review" --output "D:\migrated-v3-review"
```

在仓库根目录运行全量自动化测试：

```bash
python -m unittest discover -s tests -v
```

## 证据与透明度边界

- 定向检索结果称为 `targeted evidence review`（定向证据综述）；除非用户提供完整可复现的系统检索协议与全量导出记录，否则绝不声称 PRISMA 系统综述或数据库穷尽覆盖。
- 论文、真实作者、DOI、`arxiv_id` / `openreview_id`、实验结果和 `evidence_locator` 必须可核查；核验过全文具体章节图表才可标 `strong`，仅核对摘要或元数据必须标 `partial` 并分离 `verified` 与 `not_verified`。
- 数据集、划分/研究设计（`split_or_design`）、协议/机制（`protocol_or_regime`）、额外数据或模型规模不一致时，禁止按单一指标强行排名。
- 遵循 Cochrane-RAISE / PRISMA-trAIce 披露规范记录 AI 辅助环节与已运行核验工具，人工复核完成前如实保持 `human_verification_status: "pending"`。
