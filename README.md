# SCUT 英文新闻检索系统

信息处理课程期末项目 · Task 1 ~ Task 5

从华南理工大学英文官网新闻栏目采集站点上的全部新闻（当前共 120 篇），经清洗入库、建立索引后，通过网页界面提供检索服务。

> **当前状态**：五个 Task 全部完成，`python run_web.py` 可启动，语料 **119 篇**
> （120 篇原始数据中有 1 篇正文为空，入库时被跳过）。

---

## 一、现在仓库里有什么

| 任务 | 文件 | 状态 | 说明 |
|---|---|---|---|
| Task 1 采集 | `src/crawler.py` | ✅ **已完成** | 抓取站点**全部未采集**的新闻 → `data/news.json`（PR #1，yjhrua） |
| Task 2 清洗入库 | `src/build_database.py` | ✅ **已完成** | `news.json` → 清洗 → `data/scut_news.db`（119 条） |
| Task 3 索引检索 | `src/search.py` | ✅ **已完成** | BM25 + TF-IDF/SVD 混合检索（PR #2，samxi666666） |
| Task 4 界面 | `src/web/app.py` + `templates/` + `static/` | ⚠️ **已实现，仍需调整** | 已能与 Task 3 对接跑通，界面打磨见第七节 |
| Task 5 集成 | `run_web.py` | ✅ 已完成 | 会检查模块缺失并给出提示 |
| 数据 | `data/news.json`、`data/raw/`、`data/scut_news.db` | ✅ 已完成 | `news.json` **120 篇**、`raw/` 120 个 HTML、`scut_news.db` **119 条**（1 篇正文为空已跳过） |

依赖链（箭头方向是「谁需要谁」）：

```
crawler.py（已完成）→ news.json（120 篇）→ build_database.py（已完成）→ scut_news.db（119 条）
                                                                          ↓
                                                                search.py（已完成，读库建索引）
                                                                          ↓
                                                                web/app.py（已完成，调检索）
                                                                          ↓
                                                                run_web.py（启动入口）
```

**全链路已打通**：`python run_web.py` 启动后 `/healthz` 返回 `{"articles":119,...}`。

> 关于 119 而不是 120：`data/news.json` 里有 1 篇（`c640a58673`）正文为空，
> 入库时按规则跳过，所以数据库是 119 条。这是预期行为，不是丢了数据。

---

## 二、目录结构

```
final_program/
├── run_web.py                 # 启动入口：python run_web.py
├── requirements.txt           # 依赖清单
├── requirements-search.txt    # 检索模块的可选依赖（PR #2）
├── README.md                  # 本文件
├── README_MEMBER3.md          # Task 3 实现说明（PR #2 作者写的）
├── evaluate_search.py         # 检索评测脚本（PR #2）
│
├── src/
│   ├── __init__.py
│   ├── crawler.py             # 【已完成】Task 1 采集（430 行，PR #1）
│   ├── build_database.py      # 【已完成】Task 2 清洗入库
│   ├── search.py              # 【已完成】Task 3 索引与检索（539 行，PR #2）
│   ├── check_env.py           # 环境自检（依赖 crawler.py）
│   └── web/                   # 【已实现，仍需调整】Task 4 界面
│       ├── __init__.py
│       ├── app.py             # Flask 实例 app + 6 条路由
│       ├── templates/         # base / index / results / detail / stats / 404
│       └── static/            # css/style.css、js/app.js
│
├── tests/                     # 单元测试（PR #2）：test_search.py、test_support.py
├── tools/                     # 开发工具（PR #2）
│   ├── prepare_search_data.py #   news.json → data/search_demo.db（不动 scut_news.db）
│   └── check_web_integration.py # 对着 Flask app 跑 254 项集成检查
├── evaluation/                # 评测（PR #2）：qrels.json（人工标注）、RESULTS.md（结论）
├── examples/                  # 后端用法示例（PR #2）
├── docs/                      # 实现与验证说明（PR #2）
│
└── data/                      # 数据，只读不写逻辑
    ├── news.json              # 120 篇（2024-07-31 ~ 2026-11-30）
    ├── raw/                   # 120 个原始 HTML（离线重解析用）
    ├── scut_news.db           # SQLite，119 条（由 build_database.py 生成）
    └── PROVENANCE.json        # 数据来源与校验信息（PR #2）
```

**约定**：`templates/` 和 `static/` 必须和 `app.py` 同层。Flask 默认以 `app.py` 所在目录
为根查找模板，放到项目根目录会报 `TemplateNotFound`。

---

## 三、数据契约（所有模块共用的交换格式）

### 3.1 `data/news.json`

一个 JSON 数组，每个元素是一篇文章：

```json
{
  "id": "c640a61055",
  "url": "https://www.scut.edu.cn/en/2026/1201/c640a61055/page.htm",
  "title": "SCUT Achieves Outstanding Results at the 31st National English Speaking Competition Finals",
  "date": "2026-11-30",
  "content": "On November 28, the national finals of the 31st China Daily ...",
  "summary": "On November 28, the national finals of the 31st China Daily ...",
  "images": ["https://www.scut.edu.cn/_upload/article/images/1c/1c/50e60d3f427a9394945005c6ec53/2338e2c0-54ab-4355-9f9c-5eb7309a3499.png"],
  "image": "https://www.scut.edu.cn/_upload/article/images/1c/1c/50e60d3f427a9394945005c6ec53/2338e2c0-54ab-4355-9f9c-5eb7309a3499.png",
  "crawled_at": "2026-12-07 15:20:41"
}
```

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | string | 文章编号，取自 URL 里的 `c...a...` 段，全库唯一 |
| `url` | string | 原文链接，**去重的唯一依据** |
| `title` | string | 非空 |
| `date` | string \| null | `YYYY-MM-DD`；解析不出时为 `null` |
| `content` | string | 正文，段落之间用 `\n` 分隔 |
| `summary` | string | 摘要，取正文第一段，最多 200 字符 |
| `images` | string[] | 正文配图的绝对 URL 列表（按出现顺序去重；无图为 `[]`） |
| `image` | string \| null | 首图 URL，便于前端直接展示；无图为 `null` |
| `crawled_at` | string | 抓取时间，`YYYY-MM-DD HH:MM:SS` |

**写入规则**（`crawler.py` 必须遵守）：

1. 与已有数组**合并**，不是覆盖；
2. 按 `url` 去重，已存在的直接跳过，同一篇不重复写；
3. 写盘前按 `date` 倒序排序（`null` 当空字符串处理）；
4. `json.dump(..., ensure_ascii=False, indent=2)`，保证中文和缩进可读。

### 3.2 `data/raw/<article_id>.html`

每篇文章的原始网页，文件名就是 `id`。用途：解析规则改了以后不用重新联网。

### 3.3 `data/scut_news.db`

SQLite，表名 `news`（**已存在，只读即可**）：

```sql
CREATE TABLE IF NOT EXISTS news (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT UNIQUE,
    title       TEXT NOT NULL,
    date        TEXT,
    url         TEXT NOT NULL UNIQUE,
    content     TEXT NOT NULL,
    summary     TEXT,
    images      TEXT,
    image       TEXT,
    word_count  INTEGER,
    crawled_at  TEXT,
    stored_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_news_date  ON news(date);
CREATE INDEX IF NOT EXISTS idx_news_title ON news(title);
```

| 字段 | 说明 |
|---|---|
| `article_id` | 对应 news.json 里的 `id`，与网页路由 `/article/<article_id>` 一致 |
| `date` | `YYYY-MM-DD`，可能为 `NULL` |
| `content` | 已清洗：去标签、还原实体、去零宽字符、段落用 `\n` 分隔 |
| `images` | 正文图片 URL 列表（JSON 字符串，如 `["https://..."]`） |
| `image` | 首图 URL，便于前端直接展示；无图为 `NULL` |
| `word_count` | 正文英文词数 |
| `stored_at` | 入库时间 |

### 3.4 Task 2：`src/build_database.py` 入库契约（已完成）

**这个模块把 `news.json` 变成 `scut_news.db`，是 Task 3 的数据来源。**

| 项 | 内容 |
|---|---|
| 运行 | `python src/build_database.py`（无参数） |
| 输入 | `data/news.json`（120 篇） |
| 输出 | `data/scut_news.db`，表结构与索引见 3.3（不存在就建表） |
| 实测结果 | **119 条**入库，1 条（`c640a58673`）正文为空按规则跳过 |
| 标准输出 | 清洗统计 + 跳过明细 + 汇总「入库前 / 本批处理 / 入库后」 |

#### 已实现的行为

1. **幂等**：`url`、`article_id` 都是 `UNIQUE`，用
   `INSERT ... ON CONFLICT(url) DO UPDATE`（原地更新，`id` 不变，比 `INSERT OR REPLACE` 更适合反复运行）。
   实测跑两次，条数都是 119。
2. **文本清洗**（Task 2 的核心）：
   - 先删 `<script>/<style>` 整块，再把 `<br> <p> <div>` 等块级标签换成换行；
   - 再删剩余标签，**然后**才还原 HTML 实体（顺序反了会让 `&lt;script&gt;` 变成真标签）；
   - 删零宽字符（`\u200b`、`\ufeff`、软连字符）并做 NFC 归一化；
   - 逐行合并多余空白、丢弃空行，段落之间统一用 `\n`。
3. **派生字段**：
   - `summary`：正文第一段，超过 200 字符在词边界截断并加 `…`；
   - `word_count`：正则 `[A-Za-z][A-Za-z'-]*` 计数；
   - `stored_at`：入库时间 `YYYY-MM-DD HH:MM:SS`。
4. **校验与容错**：`title` 或 `content` 为空的记录跳过并打印编号与原因；
   `date` 不是合法 `YYYY-MM-DD` 存 `NULL`；重复 `url` 只保留一条；单条异常不影响整体。
5. **路径**用 `Path(__file__).resolve().parent.parent / "data" / ...`，在任何工作目录下都能跑。
6. **连接显式关闭**（`contextlib.closing`），避免 Windows 上文件句柄残留。

#### 验收

```powershell
python src/build_database.py      # 第一次：50 → 119 条（新增 69、更新 50）
python src/build_database.py      # 第二次：仍是 119 条（幂等）

python -c "import sqlite3;c=sqlite3.connect('data/scut_news.db');print(c.execute('select count(*) from news').fetchone());print(c.execute('select substr(content,1,120) from news limit 1').fetchone())"
```

实测数据质量：119 条 / 唯一 url 119 / 唯一 id 119 / 日期 2024-07-31 ~ 2026-11-30 /
空摘要 0 / 空日期 0 / 含标签或实体 0 条 / 平均词数 187.7。

---

## 四、Task 1：`src/crawler.py` 采集契约（已完成）

> 实现方：yjhrua（PR #1，提交 `2d2a7ac`，430 行）。本节保留作为**接口文档 + 复审标准**。

### 目标

**抓取站点上所有尚未采集的新闻**，而不是只抓最近 N 篇。
首次运行要遍历全部列表页、把没采过的文章全部下载下来；再次运行只补新增的（增量更新）。

### 站点规模与实测结果（2026-12-07）

| 项 | 数值 |
|---|---|
| 列表页 | `https://www.scut.edu.cn/en/Newsw/list.htm`，翻页规则 `list.htm` → `list2.htm` → … |
| 每页条数 | 12 条 |
| 总页数 | **10 页**（第 11 页返回 404，以此判断“没有下一页”） |
| 站点文章总数 | **120 篇** |
| 合并前 `news.json` | 50 篇（2026-06-18 ~ 2026-11-30） |
| **本次实际新增** | **70 篇**，抓完 **120 篇**（2024-07-31 ~ 2026-11-30） |
| `data/raw/` | 120 个 HTML |

> 该实现已由 PR #1 合并进 main（`src/crawler.py`，430 行）。下面的「必须做到的行为」
> 保留作为**复审标准**：以后改动爬虫时照这份清单检查，仍然适用。

### 运行方式

```powershell
python src/crawler.py              # 抓取所有未采集的新闻（已抓满时新增 0 篇）
python src/crawler.py 3            # 调试用：本次最多抓 3 篇（是“本次上限”，不是目标总数）
python src/crawler.py --backfill   # 不联网，用 data/raw 给已有文章补齐 images / image
```

### 输入 / 输出

| 项 | 内容 |
|---|---|
| 输入 | 网络：新闻列表页序列 `list.htm`、`list2.htm` … |
| 输出 1 | `data/news.json`（格式与写入规则见 3.1） |
| 输出 2 | `data/raw/<id>.html` |
| 标准输出 | 进度日志，以及结束时的汇总：`列表 M 页 / 站点 N 篇 / 本次新增 K 篇 / 当前总计 T 篇` |

> 配图：从正文容器 `div.wp_articlecontent` 提取 `<img>` 的 `src`（兼容 `data-src` / `original-src`），
> 转成绝对 URL 去重后写入 `images`，并取第一张作为 `image`；无图时为 `[]` / `null`。
> 已有 120 篇可从 `data/raw/` 离线补齐（`--backfill`），实测 113 篇有图，共 120 个图片引用。

### 必须做到的行为（验收点）

1. **翻完所有页**：从 `list.htm` 开始逐页递增，直到某页请求失败（404）**且**当前页容器内
   没有文章链接为止。不要写死「抓 50 篇」这种目标数量；可以设一个安全上限（如 200 页）
   防止死循环，但正常流程应由页面本身决定何时结束；
2. **只取新闻条目**：列表容器是 `div.right-nr.column-news-list`，只解析里面的链接，
   不要抓导航栏、页脚的链接。注意**同一篇文章会出现两次链接**（标题 + 缩略图），
   按 `article_id` 去重，否则每页会被算成 24 条；
3. **识别文章 URL**：正则 `/en/\d{4}/\d{4}/c\d+a\d+/page\.htm$`；
4. **只下载没采过的**：先比对 `news.json` 的 `url`；再看 `data/raw/<id>.html` 是否存在，
   存在就直接读本地文件、不再发请求；
5. **礼貌爬取**：串行请求，间隔 1~2 秒随机；连接超时 5s / 读取超时 20s；
6. **容错**：单篇失败打印并跳过，不影响整体；`Ctrl+C` 中断时把已抓到的部分先存盘；
7. **增量**：第二次运行新增应为 0 篇，条数不变。

### 自检与验收

数据已经抓满，现在重跑应当是「新增 0 篇」：

```powershell
python src/check_env.py        # 依赖/网络/解析逐项检查

# 当前应输出：列表 10 页 / 站点 120 篇 / 本次新增 0 篇 / 当前总计 120 篇
python src/crawler.py

# 核对数据完整性
python -c "import json;d=json.load(open('data/news.json',encoding='utf-8'));print('总数',len(d),'｜唯一 url',len({a['url'] for a in d}))"

# 网站新增文章后再跑一次，应只补新增的那几篇
```

验收标准（改动爬虫后照此复查）：

- `news.json` 总数 == **120**（或网站新增后的实际条数），且 `唯一 url` 数量 == 总数；
- 已抓满时运行输出「本次新增 0 篇」；
- `data/raw/` 下的 html 数量与 `news.json` 条数一致。

> `src/check_env.py` 会复用 `crawler.py` 里的 `LIST_URL`、`build_session()`、
> `parse_list_page()`、`parse_article()` 这几个名字。如果改写实现结构不同，
> 直接改 `check_env.py` 即可——它不属于对外契约。

**已知坑 1（TLS）**：该站只支持 `AES256-SHA` 等老式加密套件，Python 3.10+ 的 OpenSSL 默认安全等级
会拒绝，报 `SSLV3_ALERT_HANDSHAKE_FAILURE`。需要自定义 `requests` 的 `HTTPAdapter`
把 `ssl` 安全等级降到 1（`ssl.SSLContext.set_ciphers("DEFAULT@SECLEVEL=1")`），浏览器和 curl 不受影响。
`crawler.py` 里的 `LegacyTLSAdapter` 已经处理了这一点。

**已知坑 2（系统代理）**：本机开着系统代理（如 Clash 的 `127.0.0.1:7890`）时，
`requests` 会走代理，代理处理不了这个老站点 → 同样报 `SSLV3_ALERT_HANDSHAKE_FAILURE`，
看起来像是 TLS 配置失效。绕开办法：

```powershell
# 只对这一个域名禁用代理，然后运行
$env:NO_PROXY = "www.scut.edu.cn"
python src/crawler.py
```

实测（2026-12-07）：加上 `NO_PROXY` 后输出
`列表 10 页 / 站点 120 篇 / 本次新增 0 篇 / 当前总计 120 篇`，说明增量逻辑正常。

---

## 五、Task 3：`src/search.py` 检索契约（已完成）

> 实现方：samxi666666（PR #2，提交 `fcd4436`，539 行）。本节保留作为**接口文档 + 复审标准**。
>
> 现状：数据库已由 Task 2 重建为 **119 条**，引擎索引 119 篇，
> `/healthz` 返回 `{"articles":119,...}`。
> 实测性能（本机）：50 篇时建索引 138 ms、查询约 2.4 ms；119 篇语料下作者测得建索引 577 ms、查询中位 9.1 ms。

### 实现要点（写报告可以直接用）

| 环节 | 做法 |
|---|---|
| 分词 | 小写化 + 去停用词 + 轻量词干化（`_lemma`），无外部词典依赖 |
| BM25 | `idf * tf*2.5 / (tf + 1.5*(0.25 + 0.75*len/avg_len))`，即 k1=1.5、b=0.75 |
| LSA | TF-IDF + TruncatedSVD，查询向量归一化后与文档矩阵做余弦，截断到 [0,1] |
| 混合 | BM25 先按峰值归一化，再 `0.7 * 归一化BM25 + 0.3 * 语义分` |
| 噪声抑制 | 语义余弦 < 0.15 视为投影噪声，置 0，避免用无关结果填满 top-k |
| 排序稳定性 | 分数相同时按 `article_id` 打破平局，同一查询结果可复现 |
| 并发 | 索引是不可变快照，`reload()` 原子替换，读请求无锁 |

> 注意：混合分不是“原始 BM25 × 0.7 + LSA × 0.3”，BM25 先做了归一化——
> 报告里写公式时要按上面这版写，别照抄旧文档。

### 必须导出的 4 个名字

```python
from src.search import SearchEngine, SearchResult, get_engine, search
```

| 名字 | 类型 | 签名 / 说明 |
|---|---|---|
| `SearchEngine` | class | `SearchEngine(db_path=DATABASE_FILE)`；`DATABASE_FILE` 指向 `data/scut_news.db` |
| `SearchResult` | dataclass | 一条结果，见下表；必须有 `to_dict()` 返回普通 `dict` |
| `get_engine()` | function | 全局单例，第一次调用建索引，之后复用 |
| `search(query, top_k=10, mode="hybrid")` | function | 函数式快捷入口，等价于 `get_engine().search(...)` |

### `SearchEngine` 的方法

```python
engine.search(query: str, top_k: int = 10, mode: str = "hybrid") -> list[SearchResult]
engine.stats() -> dict
engine.reload() -> dict          # 数据更新后重建索引
```

- `top_k` 超过文章总数时自动截断；
- 空查询 / 纯停用词查询返回空列表，**不要抛异常**；
- 结果按综合得分降序，`rank` 从 1 开始。

### `mode` 的三种取值

| 值 | 含义 | 备注 |
|---|---|---|
| `hybrid` | 默认，BM25 0.7 + LSA 0.3 加权 | 网页默认 |
| `bm25` | 纯关键词打分 | 查询词必须字面命中 |
| `lsa` | 纯潜在语义（TF-IDF + SVD） | 能召回换了说法的文章；scikit-learn 缺失时降级为 `bm25` |

### `SearchResult` 字段（12 个，少一个前端就渲染不出来）

| 字段 | 类型 | 说明 |
|---|---|---|
| `rank` | int | 名次，从 1 开始 |
| `article_id` | str | 对应 `news.article_id`，用于跳详情页 |
| `title` | str | 标题 |
| `date` | str \| None | `YYYY-MM-DD` |
| `url` | str | 原文链接 |
| `summary` | str | 摘要 |
| `snippet` | str | 含查询词的正文片段（约 180 字），前后可带 `...` |
| `highlights` | list[str] | 需要在片段里高亮的词 |
| `score` | float | 最终得分（hybrid 模式下是混合分） |
| `score_bm25` | float | 单路得分，用于界面展示对比 |
| `score_lsa` | float | 单路得分 |
| `to_dict()` | method | 返回上述字段的 `dict`，可直接 `json.dumps` |

### `stats()` 必须返回的键

```python
{
  "articles": 50,                      # 文章数
  "date_min": "2026-06-18",            # 最早日期，可为 None
  "date_max": "2026-11-30",            # 最新日期，可为 None
  "lsa_enabled": True,                 # scikit-learn 是否可用
  "modes": ["hybrid", "bm25", "lsa"],  # 可用模式
  "hybrid_weights": [0.7, 0.3],
}
```

首页和统计页直接拿这个字典渲染，键名不要改。

### 性能要求

`SearchEngine()` 建索引应在 **1 秒内**（120 篇、2~3 万词）；单次查询 10 毫秒级。
界面层用 `get_engine()` 单例，绝不能在每次请求里新建引擎。

### 验收

```powershell
# 快速自检：导出名、字段、三种模式、边界
python -c "from src.search import get_engine; e=get_engine(); print(e.stats()); r=e.search('clean energy', 5); [print(x.rank, x.date, round(x.score,3), x.title[:50]) for x in r]"

# 命令行试跑
python src/search.py "international cooperation"
python src/search.py "clean energy" --top 5 --mode bm25

# 单元测试（33 个用例）
python -m pytest tests -q
#   或 python -m unittest discover -v

# 检索效果评测（24 条查询 × 三种模式，输出 P@5/R@5/MRR/nDCG/MAP）
python evaluate_search.py

# 网页集成检查（254 项，需要先建演示库）
python tools/prepare_search_data.py --output data/search_demo.db
python tools/check_web_integration.py --db data/search_demo.db --expect-articles 119 --full-corpus
```

> ⚠️ Windows 已知问题：`pytest` 会报 **5 failed / 3 errors**，全部是
> `PermissionError [WinError 32] 另一个程序正在使用此文件`——断言本身都通过了，
> 失败发生在临时目录清理阶段，原因是 `with sqlite3.connect(...)` 只提交事务、不关闭连接。
> 同理，`tools/prepare_search_data.py` 在某些 Windows 环境下会报错退出，并在 `data/`
> 留下 `.search-data-*.db` 临时文件（数据库本身能正常生成）。
> 修法：把 `sqlite3.connect` 换成 `contextlib.closing(...)` 或显式 `conn.close()`。

---

## 六、Task 4：`src/web/app.py` 界面契约（已实现，仍需调整）

> **前置**：`src/search.py` 已就位，`python run_web.py` 可以直接启动。
> 界面代码完整（`app.py` + 6 模板 + css/js），但仍需打磨，调整清单见本节末尾的
> **「⚠️ 界面仍需调整」**。

### 必须导出的名字

```python
# src/web/app.py
app = Flask(__name__)      # 变量名必须是 app，run_web.py 直接 import 它
```

### 路由表（6 条，路径和参数都不能改）

| 路径 | 方法 | 参数 | 返回 |
|---|---|---|---|
| `/` | GET | — | 首页 HTML：搜索框、示例查询、语料概览 |
| `/search` | GET | `q, mode, sort, page, date_from, date_to` | 结果页 HTML |
| `/article/<article_id>` | GET | 路径参数 | 详情页 HTML；查不到返回 **404** |
| `/stats` | GET | — | 统计页 HTML |
| `/api/search` | GET | `q, mode, sort, page` | JSON（结构见下） |
| `/healthz` | GET | — | `{"ok": true, "articles": 50, "lsa": true}` |

**参数约定**

| 参数 | 取值 | 非法值处理 |
|---|---|---|
| `q` | 任意字符串 | 去首尾空白、合并连续空格、截断到 120 字符 |
| `mode` | `hybrid` / `bm25` / `lsa` | 回落到 `hybrid`，**不能 500** |
| `sort` | `relevance` / `date` | 回落到 `relevance` |
| `page` | 正整数 | 非数字回落到 1；超出总页数夹到最后一页 |
| `date_from` / `date_to` | `YYYY-MM-DD` | 格式不对就当没传 |

### `/api/search` 的 JSON 结构（前端和测试脚本依赖它）

```json
{
  "query": "clean energy",
  "mode": "hybrid",
  "sort": "relevance",
  "total": 32,
  "page": 1,
  "pages": 4,
  "per_page": 10,
  "elapsed_ms": 1.6,
  "results": [
    {
      "rank": 1,
      "article_id": "c640a60466",
      "title": "SCUT and Yuexiu Group Forge Strategic Partnership ...",
      "date": "2026-11-01",
      "url": "https://www.scut.edu.cn/en/...",
      "summary": "...",
      "snippet": "...new energy and energy storage...",
      "highlights": ["energy"],
      "score": 1.0,
      "score_bm25": 3.69,
      "score_lsa": 0.789
    }
  ]
}
```

空查询时返回 `total: 0`、`results: []`，不要报错。

### HTML 页面的最低要求

不强制模板变量名，但页面上必须具备这些信息：

- **结果页**：查询词、命中总数、当前页码、每条结果的标题（链到 `/article/<id>`）、日期、
  含高亮的正文片段、得分、分页控件、当前 `mode` 与 `sort` 的回显；
- **详情页**：标题、日期、词数、原文链接、`\n` 拆段后的正文、返回结果页的链接；
- **统计页**：文章总数、日期范围、按月分布、三种模式说明。

### 高亮写法（必须）

**先转义、再插入 `<mark>`**，反了会有 XSS 或 `&lt;mark&gt;` 双重转义：

```python
from markupsafe import Markup, escape
import re

def highlight(text, words):
    html = str(escape(text or ""))
    for w in sorted({w for w in words if w}, key=len, reverse=True):
        html = re.sub(re.escape(w), lambda m: f"<mark>{m.group(0)}</mark>",
                      html, flags=re.IGNORECASE)
    return Markup(html)
```

### 其他要求

- 空查询 → 回首页提示，而不是空结果页；
- 任意异常都不能让页面白屏：至少给 404 页面；
- 索引在进程内只建一次（用 `get_engine()`），不要在请求里 `SearchEngine()`。

### 验收

```powershell
python run_web.py                       # 另开一个终端
curl.exe http://127.0.0.1:5000/healthz
curl.exe "http://127.0.0.1:5000/api/search?q=clean%20energy&mode=hybrid&page=1"
curl.exe "http://127.0.0.1:5000/api/search?q=energy&mode=evil&page=999"   # 应 200 且回落
curl.exe -o NUL -w "%{http_code}" http://127.0.0.1:5000/article/notexist  # 应 404
```

浏览器打开 `http://127.0.0.1:5000`，搜索 `clean energy` 应出现带高亮的 10 条结果、可翻页、
可切换三种模式，点击标题能进详情页。

---

### ⚠️ 界面仍需调整

页面代码（`app.py` + 6 个模板 + `style.css` + `app.js`）已经写好了，**能跑通就意味着满足课程要求**，
但它只是「够用」的水准，还需要继续打磨。接手前先明确：

**前提**：`src/search.py` 必须存在，否则 `python run_web.py` 只会打印模块缺失清单，页面出不来。

待调整的地方（按优先级）：

| 优先级 | 项 | 现状 | 改成什么 |
|---|---|---|---|
| 高 | 移动端布局 | 只在 1360px 宽度下检查过，720px 以下是简单压缩 | 真机或 DevTools 逐页过一遍，分页条、日期筛选在小屏容易挤 |
| 高 | 空态与错误态 | 只有 404 和「无结果」两个页面 | 补 500 页面、请求超时提示、非法 `article_id` 的文案 |
| 中 | 结果卡片信息密度 | 排名、标题、片段、日期、三种得分全塞在一起 | 得分默认折叠、悬停展开，减少视觉噪音 |
| 中 | 分页交互 | 纯链接跳转，整页刷新 | 可加骨架屏/加载态，或改成局部刷新（`/api/search` 已就绪） |
| 中 | 无障碍 | 只有部分 `aria-label` | 补 `role`、焦点顺序、`<mark>` 的对比度 |
| 低 | 视觉细节 | 系统字体、单一主色 | 统一间距刻度、补 hover/active 状态、加个 favicon |
| 低 | 统计页图表 | CSS 画的长条，无刻度 | 加数值轴、tooltip，或换成图表库 |
| 低 | 浏览器兼容 | 只在 Edge 上验证过 | 至少在 Chrome / Firefox 各点一遍 |

调整时的红线（**不要动**）：

- 6 条路由路径与参数名（`/api/search` 是外部契约，改了评测脚本会挂）；
- `/api/search` 返回的 JSON 键名与结构；
- `app` 变量名（`run_web.py` 直接 `import` 它）；
- `templates/` 与 `static/` 的位置（必须和 `app.py` 同层）。

改完自己截图留档，报告里要用（仓库里不再附带截图）。

---

## 七、安装与运行

```powershell
pip install -r requirements.txt
pip install -r requirements-search.txt   # 可选：LSA 语义检索（numpy / scikit-learn）

python run_web.py              # 启动网页，浏览器开 http://127.0.0.1:5000
python run_web.py 8000         # 换端口

python src/crawler.py          # Task 1：抓数据（已抓满，会显示新增 0 篇）
python src/build_database.py   # Task 2：重建数据库（news.json → scut_news.db，幂等）
```

启动后应当看到：

```
============================================================
  SCUT English News Search  -  IR Web Interface
  corpus : 119 articles  (2024-07-31 ~ 2026-11-30)
  LSA    : enabled
  url    : http://127.0.0.1:5000
  stop   : Ctrl+C
============================================================
```

> `corpus` 是 **119**：`news.json` 有 120 篇，其中 1 篇正文为空被 Task 2 跳过。

`run_web.py` 启动前会检查四个模块是否存在，缺哪个就打印对应的 README 章节。现在四个全在：

```
  模块状态：
    [就绪] src/crawler.py             Task 1  网页采集  (非运行必需)
    [就绪] src/build_database.py      Task 2  清洗入库  (非运行必需)
    [就绪] src/search.py              Task 3  索引检索  (运行必需)
    [就绪] src/web/app.py             Task 4  网页界面  (运行必需)
```

> Windows 注意：如果 `python -c "print(1)"` 没有任何输出，说明命中了微软商店的占位程序，
> 改用 `py` 或先 `conda activate base`。

---

## 八、协作规范

1. **不要改接口签名**：上面的函数名、参数、返回字段、路由路径、JSON 键名都是契约。
   确有必要调整，先在 PR 里说明，经确认后同步更新本 README。
2. **分支 + PR**：`main` 开了保护，直接 push 会被拒。
   ```powershell
   git checkout -b feature/crawler
   git add -A && git commit -m "feat: 实现 Task 1 爬虫"
   git push -u github feature/crawler
   # 然后到 GitHub 上开 PR，等 review
   ```
3. **每个任务独立可验收**：完成 Task 1 不依赖 Task 3/4，按各自的「验收」命令自测通过再提 PR。
4. **数据文件不要手改**：`data/news.json` 由爬虫写、`scut_news.db` 由 build_database 写。
5. **提交前跑一遍**：
   ```powershell
   python -m compileall src
   git status
   ```

---

## 九、常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: No module named 'src'` | 不在项目根目录，或 `src/__init__.py` 丢失 | `cd` 到根目录；确认 `__init__.py` 存在 |
| `TemplateNotFound: index.html` | `templates/` 没和 `app.py` 同层 | 挪到 `src/web/templates/` |
| `ModuleNotFoundError: No module named 'flask'` | 装到了别的解释器 | `python -m pip install flask` |
| `SSLV3_ALERT_HANDSHAKE_FAILURE` | 学校站点用老加密套件 **或**系统代理拦了 | 先试 `$env:NO_PROXY="www.scut.edu.cn"`；不行再查 HTTPAdapter 的 SECLEVEL（见 Task 1 末尾） |
| `警告：正文为空` | 网页结构变了 | 用 `data/raw/<id>.html` 离线调试选择器 |
| 日期为 `null` | 日期格式变了 | 补 `parse_date` 的匹配规则 |
| 搜索结果为空 | 索引没建好或库是空的 | 访问 `/healthz` 看 `articles` 是否为 119 |
| 抓完新文章但搜不到 | 数据库还是旧的 50 条 | 重跑 Task 2 重建 `scut_news.db` 后再启动网页 |
| `python run_web.py` 打印模块清单就退出 | 少了运行必需模块（`src/search.py` 或 `src/web/app.py`） | 看点名的那一行，按对应章节补齐 |
| `ModuleNotFoundError: No module named 'src.build_database'` | 跑到别的目录/文件被误删 | `git checkout HEAD -- src/build_database.py`；它只影响重建库，不影响网页启动 |
| 数据库 119 条，比 news.json 的 120 少一条 | `c640a58673` 正文为空，入库时按规则跳过 | 正常行为；抓取时该篇解析失败，可重新解析 `data/raw/c640a58673.html` |
| `pytest` 报 `PermissionError [WinError 32]` | `with sqlite3.connect(...)` 不关闭连接，Windows 上临时文件删不掉 | 改 `contextlib.closing(...)`；或测试里用 `TemporaryDirectory(ignore_cleanup_errors=True)`。断言本身是过的 |
| `prepare_search_data.py` 报 WinError 32 且 `data/` 多了 `.search-data-*.db` | 同上，重命名/publish 时句柄未释放 | 数据库其实已生成；删掉残留临时文件，或按上一条修复 |
| 页面能开但界面样式不对 | 静态文件路径或缓存 | `Ctrl+F5` 强刷；确认 `templates/`、`static/` 与 `app.py` 同层 |
