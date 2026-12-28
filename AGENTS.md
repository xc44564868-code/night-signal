# NightSignal 编辑部与日常运行 SOP

NightSignal 是一份**纯中文、暗色护眼、面向安静慢读与深度思考的 AI 与认知特刊**。它不是推特式快刷资讯流，也不是空洞标题党雷达；每一期精选 **40 篇**海外一手高质量长文、实战项目与深度讨论，按任务档位编译为母语级流畅中文内容，供读者在不刺眼的暗色书房界面与微信读书 EPUB 中沉心阅读。

---

## 一、不可违背的产品铁律

1. **双档位质量铁律，消灭空洞水文**：
   - 深度篇（`essay` / `playbook`）：无论处于完整档还是常规精选档，**100% 沿用完整档严苛字数、小节与深度编译门槛**，必须交付完整、详实、高信息密度的纯中文全文，严禁敷衍缩写。
   - 精选摘要篇（`digest`，仅限 `standard` 或明确指定的 `custom` 档）：**300～1,000 纯中文汉字**（编译器硬门禁窗口 `300～1,200` 汉字），讲透核心结论、关键方法/数据与价值边界，拒做空洞标题党。
2. **纯中文沉浸阅读，彻底禁用双语对照**：输出 JSON 与前端严禁保留英文原段字段（禁止 `en` / `english` 字段），不做“点击展开英文”或双语对照。
   - **术语自然保留规则**：简体中文 AI 圈通用的高频词（`Token`、`Prompt`、`Agent`、`Subagent`、`Context`、`MCP`、`Skill`、`RAG`、`CLI`、`Workflow`、`API`、`Cursor`、`Claude Code`、`Codex`、`Git`、`README`、`Markdown`、`PR` 等）自然保留不硬译；生僻概念、海外梗或首次出现的专业术语用中文白话顺手讲透。
3. **四大深度选题板块**：
   - `playbooks`（**AI 应用与高阶玩法**）：普通人用常规订阅大模型能落地什么玩法、高阶技巧、Prompt / Context 实战、工作流设计与能力边界探索；
   - `builders`（**爆款项目与创造价值/变现**）：海外近期爆款开源 AI 应用深度拆解、独立开发者用 AI 做产品/提效/一人变现的一手复盘；
   - `engineering`（**轻量实用工程与实战**）：直接服务于用 Token 造产品、省成本、提质量、搭轻量工作流的一手工程实战（严控硬核底层占比）；
   - `cognition`（**高效学习与深度认知**）：用 AI 高效学习、商业判断力、写作、决策与个人成长的深层思考。
4. **严滤噪音**：软广、卖课引流、大厂融资通稿、纯跑分新闻、套壳水文与 AI Slop 一律拦截。
5. **工具 / Agent / 省 Token / 工作流类文章 5 项适用性批注规范**：
   无论深度稿或摘要稿，凡涉及 AI/Agent 工具、CLI、MCP/Skill、省 Token 方案或自动化工作流，须在文末（`@@REFLECTION` 或固定小节）简要注明以下 5 项：
   1. 与 `Orca 调 agy` 的适配性；
   2. 作者估算与独立实测的区别；
   3. 适合老板哪个具体项目（`night-signal` / `news-one-stop` / `junwu-writer-v2` / `junwu-lite` / `news-proof-agy` / `News-image-new` / `toutiao-delivery-tracker` / `manuscript-archive` / `koubo-writer` / `video-studio`，都不契合则直说仅作思路参考）；
   4. 固定开销（常驻上下文底噪 / 进程依赖 / 维护成本）；
   5. 明确建议（试点 / 观望 / 不引入，并附一句话理由）。

---

## 二、特刊双档位与运行边界

### 1. 双档位与自定义档定义
- **`full`（完整档）**：**40 篇深度全文**（仅允许 `essay` / `playbook`，严禁混入 `digest`），全部由 **`Gemini Neon (High)`** 编译，100% 保持原完整档全部字数、小节、光学与 EPUB 门槛。
- **`standard`（常规精选档）**：**10 篇深度全文**（`essay` / `playbook`，由 **`Gemini Neon (High)`** 编译，100% 保持完整档单篇字数与小节门槛）+ **30 篇高信噪比摘要**（`GENRE: digest`，由 **`Gemini Helium`** 编译，300～1,000 纯中文汉字讲透核心结论、关键方法/数据与价值边界，硬门禁 `300～1,200` 汉字），合计 **40 篇**。
- **`custom`（自定义档）**：当老板明确指定篇数或结构时启用（`compile.py --tier custom --expected-count N`），按指定篇数校验，且每篇 `essay` / `playbook` / `digest` 仍严格执行各自对应体裁门槛。

### 2. 明确指令优先与额度提醒边界
- **明确指令优先、绝不擅自缩水**：老板明确指定篇数或要求跑完整档全文时，直接按原要求执行，**不擅自降档缩水、不额外增加审批环节**。
- **额度刷新提示边界**：临近额度刷新周期可按老板明确要求使用 `full` 完整档；**仅在确有挤占日常主生产任务**（如 `news-one-stop`、`junwu-writer-v2`、`news-proof-agy`、`News-image-new`）**额度风险时简短提醒**，无实质风险不打扰。
- **安全发布边界**：未经老板明确指令，**不新跑线上特刊、不执行 `git push` 发布线上、不改动既有期次（`docs/issues/*`、`docs/epub/*`、`data/state/seen_index.json`）或既有定时任务**。

---

## 三、宿主环境、光学与微信读书 EPUB 工程纪律

- **运行环境**：Windows + PowerShell 5.1（多条命令使用 `;` 分隔，不使用 `&&` 或 `||`）；Python 3.13+（推荐使用 `.venv\Scripts\python.exe`）。
- **UTF-8 铁律**：所有 Python 文件读写与子进程均显式指定 `encoding="utf-8"`；落盘统一采用同目录临时文件 + `os.replace()` 原子替换。
- **保密铁律**：严禁将任何 Token / API Key（含 `GITHUB_TOKEN` 或 `gh auth token` 返回值）写入仓库文件、日志或终端回显。
- **零构建前端**：`docs/` 仅使用原生 HTML5、CSS Custom Properties 与 Vanilla ES Modules，不引入 Node / Vite / React / Tailwind 等构建链；改动 `docs/styles.css` 或 `docs/app.js` 时须同步更新 `docs/index.html` 的 `?v=` 缓存破坏参数与 `docs/sw.js` 外壳缓存版本号。
- **畏光级光学红线**：`docs/` 样式与页面严禁使用 `#000`/`#000000`/`#fff`/`#ffffff`/`white`/`black`/`rgb(0,0,0)`/`rgb(255,255,255)` 等极值刺眼色；双主题引用块及全部后代保持对比度 `>= 11:1`、`opacity: 1`、`font-style: normal`。
- **微信读书 EPUB 兼容红线**：`scripts/build_epub.py` 产出的 EPUB 必须严格满足 `mimetype` 首个未压缩条目、双目录（`nav.xhtml` + `toc.ncx`）、零 `rgba(...)`、零非透明背景色、零 `opacity < 1`、零原生 `<blockquote>`（统一使用 `<div class="ns-quote">` 与实色中调边框），适配日间/羊皮纸/护眼绿/夜间全主题。

---

## 四、模型分工（固定日常主力组合）

- **Pass 1 · 语义初筛**：使用 **`Gemini Helium (High)`**，读取 `taste_profile.md` 与 `data/workspace/manifest.jsonl`，严选 **40 篇**（或老板指定篇数）写入 `data/workspace/selection.jsonl`，并标注每篇体裁（`essay` / `playbook` / `digest`）。
- **Pass 2 · 深度全文与精选摘要并发编译**：
  - **深度篇（`essay` / `playbook`）**：按 **每批 2～3 篇**拆分为多个并发子代理，统一使用 **`Gemini Neon (High)`** 在独立干净上下文中读取各自负责的 `data/workspace/raw/{cid}.json`，输出 `data/workspace/drafts/{cid}.draft`。切忌在单一长上下文中串行写完几十篇，以免后半程疲劳缩水。
  - **精选摘要篇（`digest`，仅 `standard` / `custom` 档）**：由 **`Gemini Helium`** 按批次并发编译，严格控制在 **300～1,000 纯中文汉字**，保证高信噪比与价值边界清晰。

---

## 五、日常发刊标准流程（Daily SOP）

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
{"cid":"...","category":"playbooks","genre":"essay","score":9.4,"focus":"重点深挖作者的实测边界与 HN 评论中的工程反例；若涉及工具/省Token方案，按5项规范写清Orca调agy适配性与适用项目"}
```
要求：
- 默认每期严选 **40 篇**，按 `taste_profile.md` 板块配比覆盖（`builders` 13～14、`playbooks` 13～14、`cognition` 8～9、`engineering` 4～5）；
- **`full` 档**：`genre` 仅允许 `essay`（深度长文完整精译）或 `playbook`（爆款项目/实战讨论深度拆解），严禁混入 `digest`；
- **`standard` 档**：40 篇中至少 **10 篇深度**（`essay` / `playbook`），其余最多 **30 篇精选摘要**（`digest`）；
- **`custom` 档**：按老板明确指定的篇数与体裁配比执行。

### 第 4 步：Pass 2 并发纯中文编译
按批次并发派发子代理（深度篇用 **`Gemini Neon (High)`**，摘要篇用 **`Gemini Helium`**），每个子代理读取对应的 `data/workspace/raw/{cid}.json`，写入 `data/workspace/drafts/{cid}.draft`，严格遵守以下行锚定格式：

```text
@@META
TITLE_ZH: 沉稳有深度、直指问题本质的中文标题（严禁震惊党）
CATEGORY: playbooks | builders | engineering | cognition
GENRE: essay | playbook | digest
SOURCE_LABEL: 例如 Simon Willison · HN 284赞/92评
AUTHOR: 原作者或项目名
READ_MIN: 12
TAGS: 关键词1 | 关键词2 | 关键词3

@@THESIS
2～3 句核心命题与慢读导引：说明文章探讨什么真问题、打破什么固有认知，不搞快餐剧透。

@@BODY
纯中文 Markdown 正文。支持 ## / ### 标题、列表、引用 >、表格，以及独占一行的 @@CODE:c01@@ 代码回插标记。
- essay（深度长文）：完整精译原文全部核心论点、推导过程、案例、数据与作者原味比喻，严禁缩写成干瘪摘要。
- playbook（实战拆解）：重构为结构完整的实战长文（至少 3 个 ## 小节：真实痛点、核心机制与常规模型配合技巧/Prompt、普通人动手用法或提效/变现路径、边界局限与避坑）。
- digest（精选摘要，仅 standard / custom 档）：300～1,000 纯中文汉字（硬门禁 300～1,200 汉字），直击核心结论、关键方法/实测数据与价值边界，拒绝空洞套话。

@@COMMUNITY
基于 community_voices 提炼海外一线老手的真实交锋、实测踩坑与反方观点；若确无社区评论，则单独写一行 NONE。

@@REFLECTION
文末读后沉淀与行动启发：1～2 个值得静下来深思的问题，或今天就能用常规大模型动手试的小实验。
※ 若本文涉及 AI/Agent 工具、CLI、MCP/Skill、省 Token 方案或自动化工作流，必须在此处简明附注 5 项适用性批注：
1) 与 Orca 调 agy 的适配性；2) 作者估算 vs 独立实测区别；3) 适配老板哪个具体项目（或仅作思路参考）；4) 固定开销；5) 明确建议（试点/观望/不引入 + 一句话理由）。
```

### 第 5 步：硬门禁编译打包
```powershell
# 完整档（40 篇全深度，默认）
.\.venv\Scripts\python.exe scripts\compile.py --date YYYY-MM-DD --tier full

# 常规精选档（10 篇深度 + 30 篇高信噪比摘要）
.\.venv\Scripts\python.exe scripts\compile.py --date YYYY-MM-DD --tier standard

# 自定义档（按老板明确指定篇数）
.\.venv\Scripts\python.exe scripts\compile.py --date YYYY-MM-DD --tier custom --expected-count N
```
若任一草稿因字数不足、小节缺失、档位违规、锚点残留或代码块编号错误返回退出码 `2`（`[INCOMPLETE_DRAFT]` 或 `[TIER_VIOLATION]`），只针对问题 `cid` 或配比修正后重新编译。

### 第 6 步：全量自动化验收门禁
```powershell
.\.venv\Scripts\python.exe scripts\verify.py
```
离线验证单期样本与 EPUB（不污染线上目录）：
```powershell
.\.venv\Scripts\python.exe scripts\verify.py --offline-issue <issue_json_path> --offline-epub <epub_path>
```
确认返回退出码 `0`。

### 第 7 步：经老板明确确认后提交并发布至 GitHub Pages
```powershell
git status
git add docs/ data/state/seen_index.json
git commit -m "chore(issue): publish NightSignal YYYY-MM-DD"
git push origin HEAD:main
```
> 提醒：未经老板明确发布指令，严禁执行 `git push`。
