# 自动摘要模块（News Summarization）对接说明

负责人：温一默｜提交：PR `feature/news-summarization`｜后台审核：席睿涵｜前端审核：欧阳诚骏

本文回答五个问题：做完了什么、改了哪里、怎么用和怎么接、实际测了什么、接下来谁处理。

---

## 1. 做完了什么，还没做什么

**已完成**

- `src/summarize.py`：纯标准库的英文抽取式摘要，TextRank + 新闻写作规则，无新增依赖、不联网、不需要 key。
- 网页接入：结果页每条结果显示自动摘要，详情页显示完整摘要卡片，新增 `GET /api/summary/<article_id>` 单篇摘要接口，`/api/search` 的每条结果多一个 `auto_summary` 字段。
- `tests/test_summarize.py`：20 个用例，覆盖切句、打分、长度契约、图注排除、字符规范化、缓存与真实语料抽查。
- 全库 119 篇实测统计（见第 4 节）。

**没做 / 已知短板**

1. **抽取式不改写**：句子来自原文，读起来不如人工摘要流畅，这是路线本身的上限。
2. **流程性开头偶尔当选**：`c640a60252`（首位专业学位工程博士答辩）第一句是"评审会在东莞某研究院举行"，摘要因此选了会议流程句而不是成果句。这是"首句优先"策略的代价，判断流程句需要更强的语义模型。
3. **数据源的粘连词**：`c640a59454` 正文里 `team proposed` 被清洗成 `teamproposed`（Task 2 的问题，不是摘要逻辑），会原样出现在摘要里。
4. **只支持英文**：停用词表和切句规则都是按英文写的。
5. **不处理多语言数字格式**：如 `CO 2` 这类被清洗拆开的写法会原样保留。

---

## 2. 改了哪里

| 文件 | 性质 | 说明 |
|---|---|---|
| `src/summarize.py` | **新增** | 摘要模块本体 + CLI + 进程内缓存 |
| `tests/test_summarize.py` | **新增** | 单元测试 |
| `docs/SUMMARY_MODULE.md` | **新增** | 本文 |
| `src/web/app.py` | 修改（公共文件） | 4 处：import、`summaries_for_articles()`、`_search_context()` 增加 `summaries`、`/article/<id>` 增加摘要上下文、`/api/search` 每条结果加 `auto_summary`、新增 `/api/summary/<article_id>` |
| `src/web/templates/results.html` | 修改（公共文件） | 结果卡片加一段"摘要"（完整显示，不做行数截断） |
| `src/web/templates/detail.html` | 修改（公共文件） | 正文前加摘要卡片 |
| `src/web/static/css/style.css` | 修改（公共文件） | 末尾追加 `.summary-tag / .result-autosummary / .summary-card / .summary-head / .summary-note / .summary-text` 6 条规则，未改动原有样式 |
| `src/__init__.py` | 修改 | 模块清单加两行说明 |

**没有改**：6 条原有路由的路径与参数、`/api/search` 原有 JSON 键名与结构、`app` 变量名、`templates/` 与 `static/` 的位置、`data/` 下任何文件。
所有改动都是"加字段、加路由、加样式"，不改原有语义，因此不影响检索、分类与既有验收脚本。

---

## 3. 怎么用和怎么接

### 3.1 后端调用（最简单的方式）

```python
from src.summarize import summarize_text, summarize_article, summary_for

summarize_text("正文……", title="标题")   # 任意文本 → 摘要
summarize_article(title, content)         # 数据库里的两个字段 → 摘要
summary_for("c640a61055")                 # 按 article_id 取，自动查库 + 缓存
```

### 3.2 网页层已经接好的部分

| 位置 | 变化 |
|---|---|
| `GET /search?q=...` | 每条结果多一行 `摘要 …`，完整显示不做行数截断；卡片高度随摘要长度自适应，详情页另有独立摘要卡片 |
| `GET /article/<id>` | 正文上方多一张摘要卡片，标注"抽取式 TextRank · N 字符 · M 句" |
| `GET /api/search?q=...` | `results[]` 每项多一个 `auto_summary`（字符串，可能为空串） |
| `GET /api/summary/<id>` | **新增**，返回见下 |

```json
{
  "article_id": "c640a61055",
  "title": "SCUT Achieves Outstanding Results at ...",
  "summary": "On November 28, the national finals ... third prizes.",
  "chars": 213,
  "sentences": 2,
  "method": "extractive TextRank"
}
```

未知 `article_id` 返回 `404 {"error": "article not found", "article_id": "..."}`，与 `/article/<id>` 一致。

### 3.3 性能与缓存

`get_summary_cache()` 是进程内单例（与 `search.get_engine()` 一样的用法）：

- 单篇首次计算约 0.4 ms，**全库 119 篇一次算完 52 ms**；
- 结果按 `article_id` 缓存，命中后 0.005 ms 级；
- 结果页只算当前页 10 条，不会在请求里对整个库重算。

### 3.4 命令行

```powershell
python src/summarize.py                  # 前 5 篇新旧摘要对比
python src/summarize.py --top 10
python src/summarize.py --all            # 全库统计
python src/summarize.py --article c640a61055
python src/summarize.py --text "SCUT won the championship in Tianjin. The team trained for six months."
```

### 3.5 参数（`src/summarize.py` 文件头）

| 参数 | 默认 | 作用 |
|---|---|---|
| `TARGET_CHARS` | 230 | 到这一长度就不再追加句子 |
| `HARD_MAX_CHARS` | 340 | 单句预算上限；超了就跳过这句找更短的 |
| `MIN_SENTENCES` / `MAX_SENTENCES` | 2 / 5 | 句子数范围 |
| `DEDUPE_THRESHOLD` | 0.75 | Jaccard 超过就算重复句 |
| `LEAD_BOOST` | 0.35 | 靠前位置加成 |
| `WEAK_START_PENALTY` | 0.65 | `He/This/However` 开头打折 |
| `TITLE_BOOST` | 0.30 | 与标题共词加成 |
| `LENGTH_PENALTY_BASE` | 320 | 长句折算基准 |
| `BACKGROUND_PENALTY` / `BOILERPLATE_PENALTY` | 0.80 / 0.35 | 背景句、导航类套话降权 |
| `ABSOLUTE_MAX_CHARS` | 480 | 极端情况才截断的硬上限 |

**长度策略**：字数和句数是"软区间"而非硬截断——宁可长 30 个字符，也不把句子切成半句。全库实测 213–463 字符、平均 295，没有一篇以省略号结尾。

**字符规范化**：原文里 `high‑energy` 用的是 U+2011（非断行连字符），Windows 默认字体栈没有这个字形，页面会画成方块 `high□energy`。摘要输出前由 `_normalize_glyphs()` 把 U+2011/U+2010 换成 `-`、U+00A0/U+2009 换成普通空格、去掉 U+200B/`\ufeff` 这类零宽字符。只作用于摘要文本，数据库里的原文不动。

**样式**：结果卡片摘要完整显示（不加 `line-clamp`），高度随文字自适应，一篇最长约 7 行；详情页另有独立摘要卡片。

---

## 4. 实际测了什么

环境：Windows + Python 3.13；`python src/build_database.py` 生成的 `data/scut_news.db`（119 条）。

| 测试 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `python -m unittest tests.test_summarize -v` | **20 项全过**（含真实语料 25 篇长度契约检查） |
| 全库摘要 | `python src/summarize.py --all` | 119/119 生成；平均 295、最短 213、最长 463 字符；平均 1.8 句；与原摘要完全相同 **0 篇**；词重合度 0.611；以省略号结尾 0 篇 |
| 集成检查 | `python tools/check_web_integration.py --expect-articles 119 --full-corpus` | **passed: true / 254 项通过**（原有契约未被破坏） |
| 结果页 | `GET /search?q=clean energy` | 200，10 条结果各带摘要；首次 148 ms（含建索引+算 10 条摘要），第二次 7 ms |
| 详情页 | `GET /article/c640a61055` | 200，摘要卡片显示"抽取式 TextRank · 213 字符 · 2 句" |
| 单篇接口 | `GET /api/summary/c640a61055` | 200，字段齐全 |
| 接口 404 | `GET /api/summary/notexist` | 404 + JSON 错误说明 |
| 检索接口 | `GET /api/search?q=energy` | `results[0].auto_summary` 非空，原有键名不变 |

未测：真机移动端宽度下的摘要卡片样式（前端由欧阳诚骏把关）、IE/旧版浏览器。

新旧对比样例（`python src/summarize.py --top 3`）：

```
c640a61055
旧 : On November 28, the national finals ... concluded in Tianjin. SCUT students won one first prize, two…
新 : On November 28, the national finals of the 31st China Daily “21st Century Cup” National English
     Speaking Competition concluded in Tianjin. SCUT students won one first prize, two second prizes
     and two third prizes.  (213 chars)
```

旧摘要切在 `two…`，新摘要是完整的两句，且补上了旧摘要丢掉的关键结果。

---

## 5. 接下来谁处理

| 事项 | 谁 |
|---|---|
| 后台代码审核（`src/summarize.py`、`app.py` 的 5 处改动、接口字段） | 席睿涵 |
| 前端审核（results.html / detail.html / style.css 的 6 条样式） | 欧阳诚骏 |
| 公共文件合并与整套系统重新接通 | 敬子杭 |
| 12/17–18 验收问题修复 | 温一默 |
| 报告素材：方法、参数表、对比截图、测试结果 | 温一默 → 吴逸萱 |

**给审核人的提示**：`app.py` 的改动都是追加式（新增函数、新增字段、新增路由），若不希望保留结果卡片上的摘要，只需删掉 `results.html` 里 `{% set auto = summaries.get(...) %}` 那一段，后端接口与详情页不受影响。

---

## 6. 方法说明（报告可直接用）

1. **切句**：按 `[.!?] + 空白` 粗切，再用缩写表（`Dr./U.S./e.g.`）、单字母缩写（`J. Smith`）、小写开头三段规则把切错的地方拼回去；段落换行视为硬边界。
2. **分词**：只保留英文词与数字，小写化，去停用词（含 `scut/university` 这类全库通用词）。
3. **相似度**：共同词数 ÷ (log|A| + log|B|)，用对数压制长句。
4. **TextRank**：以相似度矩阵为图的 PageRank，`d=0.85`，收敛阈值 `1e-4`。
5. **新闻规则加权**：位置加成、坏开头降权、标题共词加成、长度折算、事实句微加成、背景/套话/图注降权、重复句剔除。
6. **选句**：默认保留首句（新闻倒金字塔），再按权重贪心追加，受"软字符预算 + 句子数上下限"约束；输出按原文顺序拼接，不切句。

为什么选抽取式：不联网、不需要 API key、每一步可解释，答辩现场断网也能跑；代价是不改写、个别文章仍会出现指代不明的句子，已在第 1 节写明。
