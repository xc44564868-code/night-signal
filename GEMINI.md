# NightSignal 编辑部与日常运行 SOP

NightSignal 是一份**纯中文、暗色护眼、面向安静慢读与深度思考的 AI 与认知特刊**。它不是推特式快刷资讯流，也不是三句话摘要雷达；每一期精选 **28～32 篇（目标 30 篇）** 海外一手高质量长文、实战项目与深度讨论，编译为母语级流畅中文全文，供读者在不刺眼的暗色书房界面中沉心精读。

---

## 一、不可违背的产品铁律

1. **只出深度正文，消灭快餐摘要**：入选的每一篇都必须交付完整、详实、高信息密度的纯中文正文，严禁敷衍缩写。
2. **纯中文沉浸阅读，彻底禁用双语对照**：输出 JSON 与前端严禁保留英文原段字段（禁止 `en` / `english` 字段），不做“点击展开英文”或双语对照。
   - **术语自然保留规则**：简体中文 AI 圈通用的高频词（`Token`、`Prompt`、`Agent`、`Subagent`、`Context`、`MCP`、`Skill`、`RAG`、`CLI`、`Workflow`、`API`、`Cursor`、`Claude Code`、`Codex`、`Git`、`README`、`Markdown`、`PR` 等）自然保留不硬译；生僻概念、海外梗或首次出现的专业术语用中文白话顺手讲透。
3. **四大深度选题板块**：
   - `playbooks`（**AI 应用与高阶玩法**）：普通人用常规订阅大模型能落地什么玩法、高阶技巧、Prompt / Context 实战、工作流设计与能力边界探索；
   - `builders`（**爆款项目与创造价值/变现**）：海外近期爆款开源 AI 应用深度拆解、独立开发者用 AI 做产品/提效/一人变现的一手复盘；
   - `engineering`（**技术深水区与大神实战**）：海外一线技术作者对 AI 工程实践、系统架构与真实边界的深度长文；
   - `cognition`（**深度认知与思维模型**）：引发深层思考的认知、判断力、写作、决策与个人成长长文。
4. **严滤噪音**：软广、卖课引流、大厂融资通稿、纯跑分新闻、套壳水文与 AI Slop 一律拦截。

---

## 二、宿主环境与工程纪律

- **运行环境**：Windows + PowerShell 5.1（多条命令使用 `;` 分隔，不使用 `&&` 或 `||`）；Python 3.13+（推荐使用 `.venv\Scripts\python.exe`）。
- **UTF-8 铁律**：所有 Python 文件读写与子进程均显式指定 `encoding="utf-8"`；落盘统一采用同目录临时文件 + `os.replace()` 原子替换。
- **保密铁律**：严禁将任何 Token / API Key（含 `GITHUB_TOKEN` 或 `gh auth token` 返回值）写入仓库文件、日志或终端回显。
- **零构建前端**：`docs/` 仅使用原生 HTML5、CSS Custom Properties 与 Vanilla ES Modules，不引入 Node / Vite / React / Tailwind 等构建链。
- **畏光级光学红线**：`docs/` 样式与页面严禁使用 `#000`/`#000000`/`#fff`/`#ffffff`/`white`/`black`/`rgb(0,0,0)`/`rgb(255,255,255)` 等极值刺眼色。

---

## 三、模型分工（固定日常主力组合）

- **Pass 1 · 语义初筛**：使用 **`Gemini Helium (High)`**，读取 `taste_profile.md` 与 `data/workspace/manifest.jsonl`，严选 **28～32 篇（目标 30 篇）** 写入 `data/workspace/selection.jsonl`。
- **Pass 2 · 深度纯中文编译**：将入选篇目按 **每批 2～3 篇** 拆分为多个并发子代理，统一使用 **`Gemini Neon (High)`** 在独立干净上下文中读取各自负责的 `data/workspace/raw/{cid}.json`，输出纯文本行锚定草稿 `data/workspace/drafts/{cid}.draft`。切忌在单一长上下文中串行写完 30 篇，以免后半程疲劳缩水。

---

## 四、日常发刊标准流程（Daily SOP）

### 第 1 步：采集海外一手信源
```powershell
.\.venv\Scripts\python.exe scripts\fetch.py --hours 48 --hn-hours 48
```
> 首次实跑或周刊回补时可放宽窗口：`--hours 168 --hn-hours 96 --github-days 21`。

### 第 2 步：去重聚类、强制全文回源与残次品剔除
```powershell
.\.venv\Scripts\python.exe scripts\clean_cluster.py
```
检查终端输出的信源健康表，确认 `data/workspace/manifest.jsonl` 候选充足且全文回源正常。

### 第 3 步：Pass 1 语义初筛（Gemini Helium (High)）
让 `Gemini Helium (High)` 阅读 `taste_profile.md` 与 `data/workspace/manifest.jsonl`，输出 `data/workspace/selection.jsonl`（每行一个 JSON 对象）：
```json
{"cid":"...","category":"engineering","genre":"essay","score":9.4,"focus":"重点深挖作者的实测边界与 HN 评论中的工程反例"}
```
要求：
- 总数控制在 **28～32 篇（默认目标 30 篇）**；
- `playbooks` / `builders` / `engineering` / `cognition` 四大板块均衡覆盖（每板块约 7～8 篇）；
- `genre` 仅允许 `essay`（深度长文完整精译）或 `playbook`（爆款项目/实战讨论深度拆解）。

### 第 4 步：Pass 2 并发深度纯中文编译（Gemini Neon (High)）
按每批 2～3 篇并发派发子代理，每个子代理读取对应的 `data/workspace/raw/{cid}.json`，写入 `data/workspace/drafts/{cid}.draft`，严格遵守以下行锚定格式：

```text
@@META
TITLE_ZH: 沉稳有深度、直指问题本质的中文标题（严禁震惊党）
CATEGORY: playbooks | builders | engineering | cognition
GENRE: essay | playbook
SOURCE_LABEL: 例如 Simon Willison · HN 284赞/92评
AUTHOR: 原作者或项目名
READ_MIN: 12
TAGS: 关键词1 | 关键词2 | 关键词3

@@THESIS
2～3 句核心命题与慢读导引：说明文章探讨什么真问题、打破什么固有认知，不搞快餐剧透。

@@BODY
完整深度纯中文 Markdown 正文。支持 ## / ### 标题、列表、引用 >、表格，以及独占一行的 @@CODE:c01@@ 代码回插标记。
- essay：完整精译原文全部核心论点、推导过程、案例、数据与作者原味比喻，严禁缩写成干瘪摘要。
- playbook：重构为结构完整的实战长文（至少 3 个 ## 小节：真实痛点、核心机制与常规模型配合技巧/Prompt、普通人动手用法或提效/变现路径、边界局限与避坑）。

@@COMMUNITY
基于 community_voices 提炼海外一线老手的真实交锋、实测踩坑与反方观点；若确无社区评论，则单独写一行 NONE。

@@REFLECTION
文末读后沉淀与行动启发：1～2 个值得静下来深思的问题，或今天就能用常规大模型动手试的小实验。
```

### 第 5 步：硬门禁编译打包
```powershell
.\.venv\Scripts\python.exe scripts\compile.py --date 2026-12-23
```
若任一草稿因字数不足、小节缺失、锚点残留或代码块编号错误返回退出码 `2`（`[INCOMPLETE_DRAFT]`），只针对该 `cid` 补全重写后重新编译。

### 第 6 步：全量自动化验收门禁
```powershell
.\.venv\Scripts\python.exe scripts\verify.py
```
确认返回退出码 `0`。

### 第 7 步：提交并发布至 GitHub Pages
```powershell
git status
git add docs/ data/state/seen_index.json
git commit -m "chore(issue): publish NightSignal YYYY-MM-DD"
git push origin HEAD:main
```
