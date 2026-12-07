# SCUT 英文新闻检索系统

信息处理课程期末项目 —— Task 1 ~ Task 5

从华南理工大学英文官网新闻栏目采集最近 50 篇文章，经清洗入库、建立索引后，
通过网页界面提供检索服务。

数据来源：<https://www.scut.edu.cn/en/Newsw/list.htm>

---

## 目录结构

```
final_program/
├── run_web.py             # 网页启动入口：python run_web.py
├── src/
│   ├── __init__.py
│   ├── crawler.py         # 爬虫主程序
│   ├── check_env.py       # 环境自检脚本（网络/依赖/解析都查一遍）
│   ├── build_database.py  # 文本处理 + 写入 SQLite
│   ├── search.py          # 信息检索（BM25 + LSA 混合）
│   └── web/               # 网页层
│       ├── app.py         # Flask 后端（路由 / 检索 / 分页 / 高亮）
│       ├── templates/     # Jinja2 模板：base/index/results/detail/stats/404
│       └── static/        # css / js
├── data/
│   ├── news.json          # 50 篇文章的结构化数据（爬虫输出）
│   ├── raw/               # 每篇文章的原始 HTML，用于调试和离线重解析
│   └── scut_news.db       # SQLite 数据库（build_database.py 生成）
├── docs/                  # 报告与截图
├── requirements.txt
└── README.md
```

---

## 运行方法

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

> 注意：Windows 上直接敲 `python` 可能命中微软商店的占位程序（它不报错也不执行）。
> 如果 `python -c "print(1)"` 没有任何输出，就改用 `py` 或先激活 conda 环境。

### 2. 先自检（推荐）

```bash
python src/check_env.py
```

会逐项检查 Python 版本、依赖库、DNS、HTTPS 连接、列表页解析、文章页解析。

### 3. 运行爬虫

```bash
python src/crawler.py        # 抓满 50 篇
python src/crawler.py 3      # 只抓 3 篇，用于快速测试
```

程序会：

1. 自动翻页（`list.htm` → `list2.htm` → …），每页 12 条
2. 检查 `data/news.json`，**已下载的文章直接跳过，不会重复请求**
3. 逐篇下载、解析标题 / 日期 / 正文，写入 `data/news.json`
4. 每篇文章的原始网页存到 `data/raw/<编号>.html`

再次运行只会补下新增的文章。

### 4. 文本处理并写入 SQLite

```bash
python src/build_database.py
```

程序会读取 `data/news.json`，对文本做清洗（去 HTML 标签、还原 HTML 实体、清理零宽字符、合并空白、按段落整理），
提取标题 / 日期 / 正文 / 链接，校验后写入 `data/scut_news.db`。

`url` 是唯一键，所以**可以反复运行**：不会产生重复记录，只会更新已有记录。

### 5. 启动网页界面

```bash
python run_web.py            # 默认 5000 端口
python run_web.py 8000       # 换端口
```

然后在浏览器打开 <http://127.0.0.1:5000>。

> 必须在**项目根目录**执行。直接 `python src/web/app.py` 会让 `from src.search import ...` 失败，
> 因为那时 `sys.path[0]` 是 `src/web` 而不是项目根。

启动时会打印语料规模和索引状态：

```
============================================================
  SCUT English News Search  -  IR Web Interface
  corpus : 50 articles  (2026-06-18 ~ 2026-11-30)
  LSA    : enabled
  url    : http://127.0.0.1:5000
  stop   : Ctrl+C
============================================================
```

---

## 网页界面（Task 4）

### 页面

| 路径 | 说明 |
|---|---|
| `/` | 首页：搜索框、示例查询、语料概览 |
| `/search?q=&mode=&sort=&page=&date_from=&date_to=` | 结果页：分页、高亮、排序、模式切换、日期筛选 |
| `/article/<article_id>` | 详情页：清洗后的正文与元数据 |
| `/stats` | 统计页：按月发文量、三种模式说明 |
| `/api/search?q=&mode=&page=` | JSON 接口 |
| `/healthz` | 健康检查，返回文章数 |

### 交互要点

- **三种检索模式**在结果页顶部一键切换，URL 会同步变化（`?mode=bm25`），方便对比和写报告
- **排序**支持「相关度」和「日期（新→旧）」
- **日期筛选**限定语料区间，可与任意检索模式组合
- **关键词高亮**：后端先 `escape()` 再插 `<mark>`，避免 XSS 和二次转义
- **分页**在内存中切片，检索模块（`search.py`）的接口完全不需要改动
- 空查询直接回首页，非法 `mode`/`page` 自动回落到默认值，不会出现 500

### 设计边界

网页层只做「HTTP 包装」：参数校验 → 调 `engine.search()` → 排序分页 → 渲染。
打分、分词、索引全部留在 `search.py`，样式全部留在 `templates/` 与 `static/`。

---

## 数据库结构

数据库文件：`data/scut_news.db`，表名：`news`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER | 自增主键 |
| `article_id` | TEXT | 文章编号，唯一，取自网址的 `c…a…` 部分 |
| `title` | TEXT | 标题，不能为空 |
| `date` | TEXT | 发表日期，格式 `YYYY-MM-DD` |
| `url` | TEXT | 原文链接，唯一（防重复的关键） |
| `content` | TEXT | 正文，段落之间用 `\n` 分隔 |
| `summary` | TEXT | 摘要，正文第一段，最多 200 字符 |
| `word_count` | INTEGER | 正文英文词数 |
| `crawled_at` | TEXT | 抓取时间 |
| `stored_at` | TEXT | 入库时间 |

索引：`idx_news_date`（按日期排）、`idx_news_title`（按标题查）。

常用查询：

```sql
-- 最新的 5 条
SELECT date, title FROM news ORDER BY date DESC LIMIT 5;

-- 含某个关键词的文章
SELECT date, title, url FROM news WHERE content LIKE '%international%' ORDER BY date DESC;

-- 按月统计发文数量
SELECT substr(date, 1, 7) AS month, COUNT(*) FROM news GROUP BY month ORDER BY month;
```

---

## 信息检索接口（给 UI 用）

`src/search.py` 用 **BM25 + LSA 混合**做检索，对 UI 只暴露一个稳定接口。

### 三行接入

```python
from src.search import SearchEngine      # UI 在项目根目录时
# from search import SearchEngine        # UI 在 src 目录下时

engine = SearchEngine()                  # 建索引，约 120 ms，只做一次
results = engine.search("international cooperation", top_k=10)

for r in results:
    print(r.rank, r.date, r.score, r.title, r.url)
```

### 参数

| 参数 | 说明 |
|---|---|
| `query` | 自然语言查询，如 `"clean energy research"` |
| `top_k` | 返回条数，默认 10，超出文章总数会自动截断 |
| `mode` | `"hybrid"`（默认，BM25 0.7 + LSA 0.3）/ `"bm25"` / `"lsa"` |

### 返回值 `List[SearchResult]`

| 字段 | 说明 |
|---|---|
| `rank` | 名次，从 1 开始 |
| `article_id` | 文章编号 |
| `title` | 标题 |
| `date` | 日期 `YYYY-MM-DD` |
| `url` | 原文链接 |
| `summary` | 摘要 |
| `snippet` | 含查询词的正文片段（约 180 字），适合放在结果卡片里 |
| `highlights` | 建议高亮的词列表 |
| `score` / `score_bm25` / `score_lsa` | 混合分 / 单路分，方便演示对比 |

`r.to_dict()` 可直接 `json.dumps` 给前端。

### 其他方法

| 方法 | 用途 |
|---|---|
| `engine.stats()` | 返回文章数、日期范围、LSA 是否可用 |
| `engine.reload()` | 数据更新后重建索引 |
| `get_engine()` | 全局单例，UI 里反复调用也不会重复建索引 |
| `search(query, top_k)` | 函数式快捷入口 |

### 命令行试跑

```bash
python src/search.py "international cooperation"
python src/search.py "clean energy" --top 5 --mode bm25
python src/search.py "nature paper" --json
```

> 依赖：`scikit-learn`（用于 LSA）。没装时程序自动降级为纯 BM25，并在启动时提示。

---

## 数据格式

`data/news.json` 是一个列表，每个元素：

```json
{
  "id": "c640a61055",
  "url": "https://www.scut.edu.cn/en/2026/1201/c640a61055/page.htm",
  "title": "SCUT Achieves Outstanding Results at the 31st National English Speaking Competition Finals",
  "date": "2026-11-30",
  "content": "On November 28, the national finals of the 31st China Daily ...",
  "summary": "On November 28, the national finals of the 31st China Daily ...",
  "crawled_at": "2026-12-07 15:20:41"
}
```

| 字段 | 说明 |
|---|---|
| `id` | 文章编号，取自网址的 `c…a…` 部分 |
| `url` | 原文链接 |
| `title` | 标题 |
| `date` | 发布日期，统一为 `YYYY-MM-DD`；解析不出时为 `null` |
| `content` | 正文，段落之间用 `\n` 分隔 |
| `summary` | 摘要，取正文第一段，最多 200 字符 |
| `crawled_at` | 抓取时间 |

---

## 实现要点

1. **按链接规律识别文章**：用正则 `/en/\d{4}/\d{4}/c\d+a\d+/page\.htm$` 匹配，
   再限制在新闻列表容器 `div.right-nr.column-news-list` 内，避免把导航栏里的链接当成新闻。
2. **两级防重复**：先比对 `news.json` 里的 URL；再检查 `data/raw/<id>.html` 是否存在，
   存在就直接读本地文件，不发请求。
3. **礼貌爬取**：串行请求，每次间隔 1–2 秒随机延时，遵守 robots.txt（仅禁止 `/previous/`、`/2011/`、`/2014/`）。
4. **容错**：连接超时 5 秒 / 读取超时 20 秒，`raise_for_status()` 检查状态码，单篇失败跳过并记录，不影响整体。
5. **TLS 兼容**：该站只支持 `AES256-SHA` 等老式加密套件，Python 3.10+ 自带的 OpenSSL 3
   默认安全等级会拒绝，报 `SSLV3_ALERT_HANDSHAKE_FAILURE`。
   程序里用自定义 `LegacyTLSAdapter` 把安全等级降到 1 解决（浏览器和 curl 本来就能访问）。

---

## 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 运行后完全没输出 | `python` 指向微软商店占位程序 | 改用 `py` 或 `conda activate base` |
| `SSLV3_ALERT_HANDSHAKE_FAILURE` | OpenSSL 默认安全等级过高 | 已在代码里处理；若仍出现，跑 `check_env.py` 定位 |
| `警告：正文为空` | 网页结构变更 | 打开 `data/raw/<id>.html` 检查，修改 `extract_content()` 的候选选择器 |
| 日期为 `null` | 日期格式变更 | 在 `parse_date()` 中补充新格式 |
