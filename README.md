# SCUT 英文新闻检索系统

信息处理课程期末项目（Task 1 ~ Task 5）：从华南理工大学英文官网采集全部新闻，经清洗入库、
建立索引后，通过网页提供检索、自动摘要、新闻分类与统计。

- 数据来源：<https://www.scut.edu.cn/en/Newsw/list.htm>
- 语料规模：120 篇（其中 1 篇正文为空，入库 119 篇）
- 日期范围：2024-07-31 ~ 2026-11-30
- 技术栈：Python 3.11+ / Flask / SQLite / numpy / scikit-learn / onnxruntime + tokenizers（本地 Sentence-BERT）

---

## 目录

- [功能概览](#功能概览)
- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [模块说明](#模块说明)
- [数据说明](#数据说明)
- [网页路由](#网页路由)
- [检索算法与评测](#检索算法与评测)
- [界面设计](#界面设计)
- [常见问题](#常见问题)

---

## 功能概览

| 模块 | 文件 | 说明 |
|---|---|---|
| Task 1 采集 | `src/crawler.py` | 翻完全部列表页，抓取所有未采集的新闻，含原始 HTML 与配图字段 |
| Task 2 清洗入库 | `src/build_database.py` | 去标签、还原实体、删零宽字符、分段，写入 SQLite（幂等） |
| Task 3 索引检索 | `src/search.py` | BM25 + TF-IDF/SVD LSA + Sentence-BERT；支持 `hybrid` / `bm25` / `lsa` / `sbert` 四种模式 |
| 扩展：语义检索 | `src/semantic.py` | 本地 `all-MiniLM-L6-v2`（ONNX）编码标题与正文段落，提供语义相似度 |
| Task 4 界面 | `src/web/` | Flask + Jinja2：首页、结果页、详情页、统计页 |
| 扩展：自动摘要 | `src/summarize.py` | 纯标准库抽取式摘要（TextRank），结果页/详情页展示 |
| 扩展：新闻分类 | `src/news_categories.py` | 按标题与正文关键词分 4 类：International / Research / Education / Campus Life（其余归 Other） |
| 扩展：查询理解 | `src/query_understanding.py` | 时间表达、否定条件、近期词、同义扩展组、拼写建议（RapidFuzz + pyspellchecker） |
| 测试 | `tests/test_retrieval.py` | 14 项检索与网页行为测试（unittest） |
| Task 5 集成 | `run_web.py` | 统一启动入口，启动前检查模块 |

---

## 快速开始

```powershell
# 0. 建议 Python 3.11+（本项目在 3.14 上也已跑通）
# 1. 安装依赖
pip install -r requirements.txt

# 2. 一次性下载 MiniLM 模型并缓存文章向量（约 90 MB，写入 .models/，之后可完全离线）
python -m src.semantic

# 3. 启动网页（本项目已包含数据库，无需重新爬取）
python run_web.py            # 默认 5000 端口
python run_web.py 8000       # 换端口
```

浏览器打开 <http://127.0.0.1:5000>。

> 跳过第 2 步也能启动：没有模型时页面会把 Sentence-BERT 标记为 unavailable，
> Hybrid 自动退回 BM25 + LSA（0.7 / 0.3）。`SCUT_SBERT=0` 可强制关闭语义检索；
> 国内下载慢可先 `$env:HF_ENDPOINT = "https://hf-mirror.com"` 再跑第 2 步。
> Sentence-BERT 是否生效可看 `GET /healthz` 的 `sbert` 字段。

> 局域网访问：服务监听 `0.0.0.0`，同一网络里的设备打开 `http://<本机局域网IP>:5000`
> （`ipconfig` 查 WLAN 的 IPv4 地址）。校园网若开启客户端隔离，改用手机热点 / 隧道。

运行测试（14 项，约 5 秒）：

```powershell
python -m unittest discover -s tests -v
```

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
  LAN    : http://<本机局域网IP>:5000  (监听 0.0.0.0)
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
│   ├── semantic.py            Sentence-BERT 本地推理与段落向量缓存
│   ├── query_understanding.py 查询理解（时间/否定/同义/拼写）
│   ├── summarize.py           自动摘要（扩展）
│   ├── news_categories.py     新闻分类（扩展）
│   ├── check_env.py           环境自检
│   └── web/
│       ├── app.py             Flask 后端（7 条路由）
│       ├── templates/         base / index / results / detail / stats / 404
│       └── static/            css/style.css、js/app.js、assets/campus.jpg
│
├── tests/
│   └── test_retrieval.py      检索与网页行为测试（unittest，14 项）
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
├── docs/
│   └── screenshots/           报告用截图（task2-clean-compare.png）
│
└── .models/                   运行时生成：MiniLM 模型与段落向量（已 gitignore）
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
| `SearchEngine(db_path=...)` / `SearchEngine.from_json(...)` | 建索引；`search(query, top_k=10, mode="hybrid", date_from=..., date_to=..., exclude=[...])`、`stats()`、`vocabulary()`、`spelling_words()`、`reload()` |
| `get_engine()` | 全局单例 |
| `search(query, top_k, mode)` | 函数式快捷入口 |
| `SearchResult` | `rank / article_id / title / date / url / summary / snippet / highlights / score / score_bm25 / score_lsa / score_sbert`，`to_dict()` |

- `mode`：`hybrid`（默认）/ `bm25` / `lsa` / `sbert`。无 scikit-learn 时 LSA 自动降级为 BM25；
  无模型（或 `SCUT_SBERT=0`）时 `sbert` 降级为不带 LSA 的混合模式，`stats()["effective_modes"]` 会写明实际执行方式；
- `search()` 内部完成查询解析（时间、否定、近期词、同义扩展组），日期与否定过滤在打分前生效；
- 只输入日期表达（如 `2025`、`November 2026`、`last year`）时进入**日期浏览**：
  不计算相关度（score 为 0），按发布日期倒序列出该区间全部文章；日期 + 关键词则正常检索并按日期过滤；
- 含近期词（`latest` / `recent` / `newest` / `recently` 等）时，先保留得分 ≥ 最高分 55% 的结果，再按日期倒序；
- `exclude`：额外排除短语列表，命中其中任意短语（全部词都在文档中）的报道不会进入结果；
- 同分排序：score → date → article_id，结果稳定；
- `stats()` 返回 `articles / date_min / date_max / modes / hybrid_weights / effective_modes / lsa_enabled / sbert_enabled / corpus_sha256 / vocabulary / build_ms`；
- 命令行试跑：`python src/search.py "international cooperation" --top 5 --mode bm25`
  （也可 `--mode sbert`、`--stats`、`--no-lsa`、`--json`）。

### 扩展：语义检索 `src/semantic.py`

- 模型：`sentence-transformers/all-MiniLM-L6-v2` 的 ONNX 版本（固定 revision，SHA256 校验），
  文件为 `.models/model.onnx` 与 `.models/tokenizer.json`；
- 首次使用：`python -m src.semantic` 下载模型并预建文章向量缓存 `.models/<hash>.npy`；
  之后启动和查询都不再联网；
- 编码方式：标题 + 正文按 36 词步长、52 词窗口切段，最长 256 token，mean pooling + L2 归一；
- 文章相似度：`0.88 × 最强段落余弦 + 0.12 × 标题余弦`（截断到 0~1）；
- 运行时模型缺失或加载失败只记录 warning 并回退，不影响启动；
- 环境变量：`SCUT_SBERT=0` 关闭语义检索，`HF_ENDPOINT` 覆盖模型下载源。

### 扩展：查询理解 `src/query_understanding.py`

对用户输入做规则解析（查询原句保留用于显示）：

- 时间条件：`in / from / during / for 2025`、单独年份（如 `2027`）、`November 2026`、
  `before 2025`、`last year`、`this month`、`last month`、`past six months`；
  “今天”按北京时间计算；解析结果写入结果页日期框，并与手动日期筛选取交集，
  无交集时提示时间条件冲突；
- 近期词：`latest` / `recent` / `recently (published)` / `newest` / `up-to-date` / `lately`
  触发 `prefer_recent`：检索结果按日期倒序（见 Task 3 的 55% 门槛规则），页面同时隐藏排序下拉；
- 否定条件：`without` / `excluding` / `except (for)` / `unrelated to` / `other than` /
  `not (involving / including / related to / about)`；`not only … but also` 不当作否定；
  提取的短语按 `and` / `or` 拆分，并在检索阶段从标题+正文中过滤（`AI` 与 `artificial intelligence` 互相包含）；
- 同义扩展组（`expansion_groups`）：AI ↔ artificial intelligence、cooperation ↔ collaboration ↔ partnership、
  speech/speaking + contest/competition、gave/give/handed + back + medals/prizes/awards/alma → donate/donated、
  mud + recycle/waste/building/reuse → slurry；每组在 BM25 里按“最佳替代词的 0.4 倍”加分，
  不直接改写原查询，也不影响 LSA 的主题表达；
- 拼写建议：RapidFuzz（ratio ≥ 85）+ pyspellchecker 判断常见词，只对 ≥5 字符、未登录词表的纯小写英文词给出候选；
  查询无结果或 BM25 全为 0 时显示 “Did you mean …?” 链接（保留原查询）；
- 缺失词提示：查询词不在索引词表时，结果页/API 会提示 `No exact word matches for: …`，
  帮助区分“库里没有相关报道”与“有结果但没回答问题”。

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
页面模式为 `hybrid` / `bm25` / `sbert`（Sentence-BERT 不可用时该选项显示 `unavailable`，自动回退 `hybrid`）；
`lsa` 只保留在 `/api/search?mode=lsa` 与评测脚本中作对比。

### 评测 `evaluate_search.py`

```powershell
python evaluate_search.py           # 生成 evaluation/results.json 与 evaluation/RESULTS.md（均已 gitignore）
```

读取 `data/news.json` 与 `evaluation/qrels.json`（24 条固定查询：22 条有答案 + 2 条无答案），
对 `bm25` / `lsa` / `hybrid` / `sbert` 计算 P@5 / R@5 / MRR@5 / nDCG@5 / MAP@5、Top-1 命中、
无答案查询返回空的比例与耗时。脚本按固定的语料哈希校验数据（不受换行符差异影响）。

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
| `/` | GET | 首页：新闻卡片、示例查询、语料概览 |
| `/search` | GET | 结果页，参数 `q, mode, sort, page, date_from, date_to`；`mode` 为 `hybrid` / `bm25` / `sbert` |
| `/api/search` | GET | 检索 JSON，`mode` 额外支持 `lsa`；返回 `suggestion`、`date_only`、`empty_reason`、`date_conflict`，`results[]` 含 `category`、`auto_summary`、`score_sbert` |
| `/article/<article_id>` | GET | 详情页：正文、摘要卡片、分类标签、原文配图、原文链接 |
| `/api/summary/<article_id>` | GET | 单篇摘要 JSON；不存在返回 404 |
| `/stats` | GET | 统计页：每月发文量、类别分布、检索模式说明、接口示例 |
| `/healthz` | GET | 健康检查：`{"articles":119,"lsa":true,"sbert":true,"effective_modes":{...},"ok":true}` |

行为约定：

- `mode` 非法回落 `hybrid`；只给日期（`q=2025`）或含近期词时进入按日期倒序的浏览/“最新”模式，页面隐藏排序下拉；
- `sort` 非法回落 `relevance`；`page` 越界自动夹取；非法日期忽略；未知文章返回 404 页面；
- `/search?mode=lsa` 会回落 `hybrid`（LSA 仅在 API 与评测中提供）；
- 空结果原因（API 的 `empty_reason`）：`date_conflict`、`no_search_terms`、`no_match_in_range`、`no_match`。

---

## 检索算法与评测

### 打分方式

| 环节 | 做法 |
|---|---|
| BM25 | `idf * tf*2.5 / (tf + 1.5*(0.25 + 0.75*len/avg_len))`（k1=1.5, b=0.75）；`student` / `university` / `report` 三个泛词权重 0.25 |
| LSA | TF-IDF + TruncatedSVD，查询与文档矩阵余弦，截断到 [0,1]；0.15 以下视为 0 |
| Sentence-BERT | `all-MiniLM-L6-v2`（ONNX）：`0.88 × 最强段落余弦 + 0.12 × 标题余弦` |
| Hybrid（有 SBERT） | 按查询自适应权重：单个关键词 **70% BM25 + 30% SBERT**；2~3 词 **50% / 50%**；疑问句或更长查询 **30% BM25 + 70% SBERT**（BM25 先按峰值归一，SBERT 用余弦相似度） |
| Hybrid（无 SBERT） | 回退 `0.7 × 归一化 BM25 + 0.3 × LSA`（旧的混合方式） |
| 同义扩展 | 每组同义词按最佳替代词的 BM25 得分 ×0.4 加分（不重复计分、不替换原词） |
| 概念覆盖 | Hybrid 多概念查询：`0.7 × 分数 + 0.3 × 标题/32 词窗口内的概念覆盖`（robot/robotic/robotics 等归一为同一概念） |
| 论文证据 | “research achievement / findings” 这类泛科研查询：`0.45 × 分数 + 0.55 × 发表证据`（标题/正文出现研究以论文形式发表的表述） |
| 噪声控制 | 只命中泛词时要求语义得分下限；Hybrid 中 BM25=0 且 SBERT<0.39 的结果置 0、下限 0.14；BM25 下限为峰值×0.08；LSA 下限为 `max(0.22, 峰值×(单关键词 0.90 / 其他 0.48))`；SBERT 下限为 `max(0.29, 峰值×0.58)` |
| 近期优先 | 含 `latest` 等：保留 ≥ 最高分 55% 的结果后按日期倒序（仅在对相关度有信心的前提下） |

### 固定查询集评测

24 条固定查询（22 条有答案 + 2 条无答案；k=5；标注由 AI 生成并经人工核对来源，非盲测、非用户研究）。
本机一次运行结果（`evaluation/RESULTS.md`，可复现）：

| 模式 | P@5 | R@5 | MRR@5 | nDCG@5 | MAP@5 | Top-1 相关 | 无答案查询返回空 | 中位耗时 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bm25 | 0.418 | 0.888 | 1.000 | 0.934 | 0.845 | 1.000 | 1.00 | 1.18 ms |
| lsa | 0.436 | 0.898 | 1.000 | 0.950 | 0.878 | 1.000 | 1.00 | 1.69 ms |
| hybrid | 0.427 | 0.897 | 1.000 | 0.950 | 0.889 | 1.000 | 1.00 | 14.16 ms |
| sbert | 0.427 | 0.891 | 0.977 | 0.928 | 0.850 | 0.955 | 1.00 | 2.36 ms |

说明：LSA 仍在 API/评测中保留以作对照，网页只展示 Hybrid / BM25 / Sentence-BERT；
评测的相关系列由 `python evaluate_search.py` 重新生成，结果已 gitignore，不应作为固定真值提交。

---

## 界面设计

网页使用 `ui-handoff/` 设计稿的深色磨砂玻璃外壳（已在 Flask 中实现）：

- 顶栏：Home / Statistics 导航、SCUT News 标志、全站搜索框；
- 首页：头条新闻（大图）+ More stories + Latest news 右栏，下方示例查询；
- 结果页：标题区显示 `query · N results · Page X of Y`；模式切换
  `Hybrid · keywords + meaning` / `BM25 · keywords only` / `Sentence-BERT · meaning only`
  （模型不可用时显示 unavailable）；排序（Relevance / Latest first，浏览与“最新”查询时隐藏）、
  日期筛选、分页、命中高亮、自动摘要、分类标签、原文缩略图、按模式显示分数（Hybrid 显示 BM25 与语义两行）；
- 详情页：标题、元信息、原文配图、自动摘要卡片、正文、原文链接；
- 统计页：文章数 / 日期范围 / Sentence-BERT 状态卡片、每月发文量、类别分布、
  检索模式说明（含三种查询类型的权重与参考 Recall@5）、系统流程、接口示例。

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
| `ModuleNotFoundError: No module named 'rapidfuzz'` | 没装新依赖：执行 `pip install -r requirements.txt`（含 rapidfuzz / pyspellchecker / onnxruntime / tokenizers） |
| 页面显示 Sentence-BERT unavailable | 没下载模型：先 `python -m src.semantic`；也可用 `SCUT_SBERT=0` 主动关闭（会回退 Hybrid） |
| 模型下载慢 / 失败 | 设置 `$env:HF_ENDPOINT = "https://hf-mirror.com"` 后重跑 `python -m src.semantic` |
| 爬虫报 `SSLV3_ALERT_HANDSHAKE_FAILURE` | 学校站点用老加密套件；若本机开着系统代理，先 ` $env:NO_PROXY = "www.scut.edu.cn" ` 再运行 |
| 数据库 119 条，比 news.json 少 1 条 | `c640a58673` 正文为空，入库时按规则跳过，属正常行为 |
| 抓完新文章但搜不到 | 重跑 `python src/build_database.py` 重建数据库；模型缓存位于 `.models/`，增删文章后会自动重建 |
| 同学打不开 `http://<本机IP>:5000` | 确认已重启（监听 0.0.0.0）、Windows 防火墙允许 python.exe；校园网可能有客户端隔离，改用手机热点或 cloudflared/Pinggy 隧道 |
| 页面样式不对 | 强制刷新（Ctrl+F5）；确认 `templates/`、`static/` 与 `app.py` 同层 |
