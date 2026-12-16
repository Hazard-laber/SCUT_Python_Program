# SCUT 英文新闻检索系统

信息处理课程期末项目（Task 1 ~ Task 5）：从华南理工大学英文官网采集全部新闻，经清洗入库、
建立索引后，通过网页提供检索、自动摘要、新闻分类与统计。

- 数据来源：<https://www.scut.edu.cn/en/Newsw/list.htm>
- 语料规模：120 篇（其中 1 篇正文为空，入库 119 篇）
- 日期范围：2024-07-31 ~ 2026-11-30
- 技术栈：Python 3.10+ / Flask / SQLite / numpy / scikit-learn

---

## 目录

- [功能概览](#功能概览)
- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [模块说明](#模块说明)
- [数据说明](#数据说明)
- [网页路由](#网页路由)
- [检索算法与评测](#检索算法与评测)
- [UI 交接稿](#ui-交接稿)
- [常见问题](#常见问题)

---

## 功能概览

| 模块 | 文件 | 说明 |
|---|---|---|
| Task 1 采集 | `src/crawler.py` | 翻完全部列表页，抓取所有未采集的新闻，含原始 HTML 与配图字段 |
| Task 2 清洗入库 | `src/build_database.py` | 去标签、还原实体、删零宽字符、分段，写入 SQLite（幂等） |
| Task 3 索引检索 | `src/search.py` | BM25 + TF-IDF/SVD 混合检索，支持三种模式 |
| Task 4 界面 | `src/web/` | Flask + Jinja2：首页、结果页、详情页、统计页 |
| 扩展：自动摘要 | `src/summarize.py` | 纯标准库抽取式摘要（TextRank），结果页/详情页展示 |
| 扩展：新闻分类 | `src/news_categories.py` | 按标题与正文关键词分 4 类：International / Research / Education / Campus Life（其余归 Other） |
| 扩展：查询理解 | `src/query_understanding.py` | 时间表达、否定条件、近期优先、同义扩展、拼写建议 |
| Task 5 集成 | `run_web.py` | 统一启动入口，启动前检查模块 |

---

## 快速开始

```powershell
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动网页（本项目已包含数据库，无需重新爬取）
python run_web.py            # 默认 5000 端口
python run_web.py 8000       # 换端口
```

浏览器打开 <http://127.0.0.1:5000>。

> 局域网访问：服务监听 `0.0.0.0`，同一网络里的设备打开 `http://<本机局域网IP>:5000`
> （`ipconfig` 查 WLAN 的 IPv4 地址）。校园网若开启客户端隔离，改用手机热点 / 隧道。

可选：从零重建数据（需要联网）

```powershell
python src/crawler.py        # 抓取全部未采集新闻（可加数字限制本次抓取数量）
python src/build_database.py # 清洗 news.json 并重建数据库
```

> Windows 提示：如果 `python -c "print(1)"` 没有任何输出，说明命中的是微软商店的占位程序，
> 请改用 `py` 或先 `conda activate base`。

启动成功会看到：

```
============================================================
  SCUT English News Search  -  IR Web Interface
  corpus : 119 articles  (2024-07-31 ~ 2026-11-30)
  LSA    : enabled
  url    : http://127.0.0.1:5000
  stop   : Ctrl+C
============================================================
```

---

## 项目结构

```
final_program/
├── run_web.py                 启动入口
├── requirements.txt           依赖清单
├── evaluate_search.py         检索评测脚本
├── README.md
│
├── src/
│   ├── crawler.py             Task 1 采集
│   ├── build_database.py      Task 2 清洗入库
│   ├── search.py              Task 3 索引与检索
│   ├── query_understanding.py 查询理解（时间/否定/同义/拼写）
│   ├── summarize.py           自动摘要（扩展）
│   ├── news_categories.py     新闻分类（扩展）
│   ├── check_env.py           环境自检
│   └── web/
│       ├── app.py             Flask 后端（7 条路由）
│       ├── templates/         base / index / results / detail / stats / 404
│       └── static/            css/style.css、js/app.js、assets/campus.jpg
│
├── data/
│   ├── news.json              120 篇结构化新闻
│   ├── raw/                   120 个原始 HTML
│   ├── scut_news.db           SQLite，news 表 119 条
│   └── PROVENANCE.json        数据来源与 sha256 校验
│
├── evaluation/
│   └── qrels.json             24 条查询的相关性标注
│
├── examples/
│   └── backend_usage.py       检索接口调用示例
│
├── ui-handoff/                新 UI 设计稿（已接入 Flask，原始文件保留作对照）
│   ├── SCUT-News-Preview.html 单文件预览（图片内嵌）
│   ├── frontend/              前端源码与配图
│   └── 首页选稿与配图.csv
│
└── docs/
    └── screenshots/           报告用截图（task2-clean-compare.png）
```

---

## 模块说明

### Task 1 采集 `src/crawler.py`

```powershell
python src/crawler.py        # 抓取所有未采集新闻
python src/crawler.py 3      # 调试：本次最多抓 3 篇
```

- 列表页共 **10 页**，每页 12 条，第 11 页返回 404 作为结束标志，站点共 **120 篇**；
- 只解析列表容器 `div.right-nr.column-news-list` 内的链接，按 `article_id` 去重；
- 增量：比对 `data/news.json` 的 `url`，已存在的跳过；`data/raw/<id>.html` 存在则直接用本地文件；
- 串行请求，间隔 1~2 秒随机；单篇失败跳过；`Ctrl+C` 中断时保存已抓部分；
- 额外抽取配图：`image`（首图）与 `images`（图片列表），120 篇中 113 篇有图。

### Task 2 清洗入库 `src/build_database.py`

```powershell
python src/build_database.py
```

- 清洗：删 `<script>/<style>` 与块级标签 → 删剩余标签 → 还原 HTML 实体 → 删零宽字符 →
  合并空白 → 段落用 `\n` 分隔；
- 派生字段：`summary`（正文第一段，≤200 字符）、`word_count`、`stored_at`；
- 幂等：`url` 唯一，`INSERT ... ON CONFLICT(url) DO UPDATE`，重复运行条数不变；
- 校验：`title` 或 `content` 为空的记录跳过并提示（`c640a58673` 即此类），日期非法存 `NULL`；
- 实测：120 条原始记录 → 跳过 1 条 → **入库 119 条**。

### Task 3 索引检索 `src/search.py`

```python
from src.search import SearchEngine, SearchResult, get_engine, search

engine = get_engine()                       # 单例，首次建索引
results = engine.search("clean energy", top_k=10, mode="hybrid")
```

| 接口 | 说明 |
|---|---|
| `SearchEngine(db_path=...)` | 建索引；`search(query, top_k=10, mode="hybrid", date_from=..., date_to=..., exclude=[...])`、`stats()`、`vocabulary()`、`reload()` |
| `get_engine()` | 全局单例 |
| `search(query, top_k, mode)` | 函数式快捷入口 |
| `SearchResult` | `rank / article_id / title / date / url / summary / snippet / highlights / score / score_bm25 / score_lsa`，`to_dict()` |

- `mode`：`hybrid`（默认）/ `bm25` / `lsa`；`lsa` 不可用时自动降级为 BM25；
- `exclude`：排除词短语列表，命中其中任意短语（全部词都在文档中）的报道不会进入结果；
- 空查询返回空列表，不抛异常；同分按 `article_id` 稳定排序；
- 命令行试跑：`python src/search.py "international cooperation" --top 5 --mode bm25`。

### 扩展：查询理解 `src/query_understanding.py`

对用户输入做规则解析（不改动 BM25 / LSA / Hybrid 打分本身）：

- 时间条件：`in 2025`、`November 2026`、`before 2025`、`last year`、`this month` 解析成日期范围
  并写入结果页的日期框（与手动日期筛选取交集；无交集时提示时间条件冲突）；
- 近期优先：`latest` / `recent` / `newest` 去掉后按
  `0.7 × 相关度归一化 + 0.3 × 2^(-距今天数/90)` 重排；用户选择按日期排序时不生效；
- 否定条件：`without` / `excluding` / `except` 后的短语从正向查询移除，并在检索阶段过滤掉包含该词的报道
  （`without AI` 同时排除 `artificial intelligence`）；
- 小词表同义扩展：AI ↔ artificial intelligence、cooperation ↔ collaboration / partnership、
  speech contest ↔ speaking competition、mud → slurry、shot → injectable / osteoarthritis、
  gave … back → donate；
- 拼写建议：查询无结果时用 `difflib` 与索引词表比对，长词可纠正为候选并给出 “Did you mean …?” 链接
  （保留原查询）；
- 缺失词提示：查询词在索引词表中不存在时，结果页显示 `Not found in the news corpus: …`，
  帮助判断“库里没有相关报道”。

### 扩展：自动摘要 `src/summarize.py`

```python
from src.summarize import summarize_text, summarize_article, summary_for
```

- 纯标准库的英文抽取式摘要：TextRank 句间相似度 + 新闻写作规则（首句优先、弱开头降权、标题共词加成等）；
- 内置长度策略：目标 230 字符、硬上限 480 字符、2~5 句，不把句子截成半句；
- 字符规范化：U+2011 等无字形连字符替换为 `-`，去除零宽字符；
- 性能：单篇首次约 0.4 ms，全库 119 篇约 52 ms；`get_summary_cache()` 进程内缓存；
- 网页接入：结果页每条结果带摘要，详情页摘要卡片，`/api/search` 每条结果带 `auto_summary`，
  另有 `GET /api/summary/<article_id>`；
- 命令行：`python src/summarize.py --all` / `--article c640a61055` / `--text "..."`。

### 扩展：新闻分类 `src/news_categories.py`

- 按标题 + 正文关键词匹配，4 个类别：International / Research / Education / Campus Life（其余归 Other）；
- 结果页、详情页显示 `category` 标签；`/api/search` 每条结果带 `category`；
- `/stats` 的类别分布按已入库的 119 篇统计。

### 网页 `src/web/`

Flask 应用在 `src/web/app.py`，模板在 `src/web/templates/`，静态资源在 `src/web/static/`
（`templates/`、`static/` 必须与 `app.py` 同层，这是 Flask 的默认查找规则）。

### 评测 `evaluate_search.py`

```powershell
python evaluate_search.py           # 生成 evaluation/results.json 与 evaluation/RESULTS.md（均已 gitignore）
```

读取 `data/news.json` 与 `evaluation/qrels.json`（24 条固定查询：22 条有答案 + 2 条无答案），
对三种模式计算 P@5 / R@5 / MRR@5 / nDCG@5 / MAP@5 与耗时。

---

## 数据说明

### `data/news.json`（120 条）

| 字段 | 说明 |
|---|---|
| `id` | 文章编号（取自 URL 的 `c...a...` 段） |
| `url` | 原文链接（去重依据） |
| `title` | 标题 |
| `date` | `YYYY-MM-DD` 或 `null` |
| `content` | 正文，段落用 `\n` 分隔 |
| `summary` | 原文摘要（正文第一段，≤200 字符） |
| `crawled_at` | 抓取时间 |
| `image` | 首图 URL（可能为空） |
| `images` | 图片 URL 列表 |

### `data/scut_news.db`（119 条）

表 `news`：

```sql
CREATE TABLE IF NOT EXISTS news (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT UNIQUE,
    title       TEXT NOT NULL,
    date        TEXT,
    url         TEXT NOT NULL UNIQUE,
    content     TEXT NOT NULL,
    summary     TEXT,
    word_count  INTEGER,
    crawled_at  TEXT,
    stored_at   TEXT,
    images      TEXT,
    image       TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_date  ON news(date);
CREATE INDEX IF NOT EXISTS idx_news_title ON news(title);
```

### `data/PROVENANCE.json`

记录数据来源仓库、抓取提交、语料 sha256、有效记录数（119）与被排除的空正文记录。

---

## 网页路由

| 路由 | 方法 | 说明 |
|---|---|---|
| `/` | GET | 首页：搜索框、示例查询、语料概览 |
| `/search` | GET | 结果页，参数 `q, mode, sort, page, date_from, date_to` |
| `/api/search` | GET | 检索 JSON，含 `results[].category`、`results[].auto_summary` |
| `/article/<article_id>` | GET | 详情页：正文、摘要卡片、分类标签、原文链接 |
| `/api/summary/<article_id>` | GET | 单篇摘要 JSON；不存在返回 404 |
| `/stats` | GET | 统计页：每月发文量、类别分布、检索模式说明 |
| `/healthz` | GET | 健康检查：`{"articles":119,"lsa":true,"ok":true}` |

行为约定：`mode` 非法回落 `hybrid`，`sort` 非法回落 `relevance`，`page` 越界自动夹取，
非法日期忽略；空查询回首页；未知文章返回 404 页面。

---

## 检索算法与评测

| 环节 | 做法 |
|---|---|
| BM25 | `idf * tf*2.5 / (tf + 1.5*(0.25 + 0.75*len/avg_len))`（k1=1.5, b=0.75） |
| LSA | TF-IDF + TruncatedSVD，查询向量与文档矩阵余弦，截断到 [0,1] |
| 混合 | BM25 先按峰值归一化，再 `0.7*归一化BM25 + 0.3*语义分` |
| 噪声抑制 | 语义余弦 < 0.15 置 0 |
| 性能 | 119 篇建索引约 0.6 s；混合模式查询中位 ~9 ms（本机一次测量） |

24 条固定查询的评测结果（k=5；标注由 AI 生成并经人工核对来源，非盲测）：

| 模式 | P@5 | R@5 | MRR@5 | nDCG@5 | MAP@5 |
|---|---:|---:|---:|---:|---:|
| bm25 | 0.418 | 0.888 | 1.000 | 0.935 | 0.847 |
| lsa | 0.436 | 0.898 | 1.000 | 0.950 | 0.878 |
| hybrid | 0.418 | 0.882 | 1.000 | 0.947 | 0.865 |

---

## 界面设计

网页使用 `ui-handoff/` 设计稿的深色磨砂玻璃外壳（已在 Flask 中实现）：

- 顶栏：Home / Statistics 导航、SCUT News 标志、全站搜索框；
- 首页：头条新闻（大图）+ More stories + Latest news 右栏，下方示例查询；
- 结果页：保留模式切换（Hybrid · keywords + meaning / BM25 · keywords only / LSA · meaning only）、
  排序（Relevance / Latest first）、日期筛选、分页、命中高亮、自动摘要、分类标签、得分与原文缩略图；
- 详情页：标题、元信息、原文配图、自动摘要卡片、正文、原文链接；
- 统计页：文章数 / 日期范围 / LSA 状态卡片、每月发文量、类别分布、模式说明、接口示例。

实现位置：`src/web/templates/*.html`、`src/web/static/css/style.css`、
`src/web/static/js/app.js`、`src/web/static/assets/campus.jpg`（背景图）。

`ui-handoff/` 仍保留原始设计稿供对照：`SCUT-News-Preview.html` 是单文件静态预览
（10 条示例数据，可试搜 `robotics` / `research` / `no-match`）；`frontend/` 是未接入前的原始前端源码。

---

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `ModuleNotFoundError: No module named 'src'` | 不在项目根目录；`cd` 到 `final_program` 再执行，并用 `python run_web.py` 启动 |
| `TemplateNotFound: index.html` | `templates/` 必须与 `app.py` 同层（`src/web/templates/`） |
| `python` 没有输出 | 命中微软商店占位程序，改用 `py` 或激活 conda |
| 爬虫报 `SSLV3_ALERT_HANDSHAKE_FAILURE` | 学校站点用老加密套件；若本机开着系统代理，先 ` $env:NO_PROXY = "www.scut.edu.cn" ` 再运行 |
| 数据库 119 条，比 news.json 少 1 条 | `c640a58673` 正文为空，入库时按规则跳过，属正常行为 |
| 抓完新文章但搜不到 | 重跑 `python src/build_database.py` 重建数据库 |
| 同学打不开 `http://<本机IP>:5000` | 确认已重启（监听 0.0.0.0）、Windows 防火墙允许 python.exe；校园网可能有客户端隔离，改用手机热点或 cloudflared/Pinggy 隧道 |
| 页面样式不对 | 强制刷新（Ctrl+F5）；确认 `templates/`、`static/` 与 `app.py` 同层 |
