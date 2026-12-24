# NightSignal

> **纯中文、暗色护眼、安静慢读的深度 AI 与认知特刊。**
>
> 在线阅读：[https://xc44564868-code.github.io/night-signal/](https://xc44564868-code.github.io/night-signal/)

---

## 产品定位

NightSignal 彻底拒绝推特式快刷资讯流和三句话快餐雷达。每一期从 40 个活跃海外一手博客、Hacker News、Lobste.rs 与近期爆款 GitHub 开源项目中抓取并回源完整全文，经语义严选出 **30 篇（28～32 篇）** 高信息密度主题，编译为母语级流畅中文全文，覆盖四大板块：

- **AI 应用与高阶玩法 (`playbooks`)**：常规订阅大模型的高阶使用技巧、Prompt/Context 实战、工作流设计与能力边界探索。
- **爆款项目与创造价值/变现 (`builders`)**：海外近期爆款开源 AI 应用拆解、独立开发者用 AI 做产品与一人变现的详实复盘。
- **技术深水区与大神实战 (`engineering`)**：海外一线技术作者对 Agent、系统架构与工程边界的一手长文实测。
- **深度认知与思维模型 (`cognition`)**：关于判断力、写作、品味、系统思考与个人长期成长的耐读长文。

---

## 阅读体验特性

- **畏光级双暗色书房主题**：默认「暖墨书房」与「深石板夜读」一键切换，全程零纯极值刺眼色、首帧零闪眼、抗暗底文字光晕。
- **安静书页与章节目录**：黄金 66ch 行宽、桌面端侧边联动 TOC、字号/行高/无衬线与宋刻衬线切换、代码块一键复制。
- **慢读记忆与永久离线书架**：自动记录并恢复阅读进度与滚动位置；基于原生 `IndexedDB` 永久离线保存收藏的完整纯中文文章，并支持一键导出书架 JSON 与复制 AI 品味校准摘要。
- **零构建 PWA**：原生 HTML5 + CSS Custom Properties + Vanilla ES Modules，开箱即部署于 GitHub Pages（`/docs`）。

---

## 本地运行与日常发刊

### 1. 安装 Python 依赖（Python 3.13+）
```powershell
uv venv .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
```

### 2. 日常发刊 SOP（详见 `AGENTS.md` / `GEMINI.md`）
```powershell
# 1. 异步采集海外一手信源
.\.venv\Scripts\python.exe scripts\fetch.py --hours 48 --hn-hours 48

# 2. 跨源聚类、强制全文回源与残次品过滤
.\.venv\Scripts\python.exe scripts\clean_cluster.py

# 3. Pass 1（Gemini Helium (High)）初筛 -> data/workspace/selection.jsonl
# 4. Pass 2（Gemini Neon (High) 并发批次）深度编译 -> data/workspace/drafts/{cid}.draft

# 5. 防偷懒硬门禁打包
.\.venv\Scripts\python.exe scripts\compile.py --date 2026-12-23

# 6. 全量自动化验收
.\.venv\Scripts\python.exe scripts\verify.py
```

### 3. 本地预览阅读站
```powershell
python -m http.server 8765 --directory docs
```
访问 `http://127.0.0.1:8765/`。
