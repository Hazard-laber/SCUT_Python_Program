# 三号：SCUT 英文新闻搜索模块

这是一套按团队分工图编写的三号程序：**关键词检索、新闻索引、语义检索、相关性排序和检索效果评估**。按照二号爬虫数据和现有网页接口独立实现，未读取或使用 Git 历史中的三号参考实现。

运行环境：Python **3.10 或以上**。全部检索在本地完成，不需要 API Key，也不下载预训练模型。随包附带二号的原始 JSON 数据，便于直接演示。

## 1. 立即运行

在本文件所在目录打开终端。

```bash
# 最简运行：无第三方依赖，直接搜索二号 JSON
python src/search.py "international cooperation" --data data/news.json --mode bm25

# 安装可选依赖后，可使用 LSA 和融合检索
python -m pip install -r requirements-search.txt
python src/search.py "clean energy" --data data/news.json --mode hybrid --top 5

# 查看数据和索引状态
python src/search.py --data data/news.json --stats

# 交互式搜索：/quit 退出、/stats 查看状态、/reload 重载数据
python src/search.py --data data/news.json --interactive

# 输出普通 JSON，便于后端接入
python src/search.py "cancer treatment" --data data/news.json --json

# 日期过滤，两端均包含
python src/search.py "research" --data data/news.json --date-from 2026-01-01 --date-to 2026-11-30
```

`python` 在部分 macOS/Linux 环境中需写为 `python3`。建议在虚拟环境安装依赖。未安装 scikit-learn 时，`lsa` 和 `hybrid` 请求会透明降级为 BM25，CLI 会提示，`stats()` 会说明实际模式。

## 2. 二号数据的实际情况

来源：[团队 PR #1](https://github.com/Hazard-laber/SCUT_Python_Program/pull/1)，对应爬虫提交 `2d2a7ac3826614ceb26c51ffa7200bbdc351d5ad`；接口核对使用主分支快照 `f5816f21430cd68ab720db3c9e4f80c4012684e4`。

- `data/news.json` 有 **120 条记录**。
- `c640a58673`（Our history and mission: an image video）正文为空，按已有契约跳过，**有效全文索引为 119 篇**。程序不会补造正文。
- 上游 `data/scut_news.db` 仍只有 **50 条**；直接读取旧库只能搜索这 50 条。
- JSON 的 `id` 转为数据库及搜索结果中的 `article_id`，原 URL 保留，兼容 `/article/<article_id>`。

可直接读 JSON 开发搜索。需要与网页联调时，用下面的工具生成**独立演示库**：

```bash
python tools/prepare_search_data.py
python examples/backend_usage.py --db data/search_demo.db
```

工具默认生成 `data/search_demo.db`；已有输出时拒绝覆盖。明确需要重新生成时使用 `--replace`。如果团队的 Task 2 已完成，应使用它生成的正式数据库；本工具仅用于三号独立验收及衔接，不替代队友的贡献。

```bash
# 在四号确认数据更新路径后，也可生成正式库；已有库需显式 --replace
python tools/prepare_search_data.py --output data/scut_news.db --replace
```

## 3. 上传 GitHub 的方法

**推荐上传包：`SCUT_Member3_GitHub_Upload.zip`。** 解压后把其中的文件按相同路径放到团队仓库根目录。它不含二号 JSON、不含数据库、不含 `src/__init__.py`，不会替换团队 README、爬虫或网页代码。

**完整演示包：`SCUT_Member3_Search.zip`。** 包含源码、二号原始数据、测试和评估资料；适合先在独立目录运行。

上传的核心文件如下：

| 文件或目录 | 用途 |
|---|---|
| `src/search.py` | 三号主程序，兼容现有网页契约 |
| `requirements-search.txt` | 三号可选依赖；原仓库 requirements.txt 已包含所需检索依赖 |
| `tools/prepare_search_data.py` | JSON 到 SQLite 的独立演示桥接工具 |
| `tools/check_web_integration.py` | 使用原 Flask 网页进行接口验收 |
| `examples/backend_usage.py` | 四号可运行的调用示例 |
| `tests/` | 检索边界、数据桥接、评价公式等测试 |
| `evaluate_search.py`、`evaluation/` | 固定查询标签、评估程序、逐查询结果及指标 |
| `docs/`、`README_MEMBER3.md` | 算法、接入和验收说明 |

若已有同名 `src/search.py`，本文件可作为本次三号独立实现替换；不必保留或拼接旧实现。

## 4. 四号接入：保持原调用方式

```python
from src.search import SearchEngine, SearchResult, get_engine, search

# 默认读取仓库 data/scut_news.db，全进程复用同一个引擎
engine = get_engine()
rows = [r.to_dict() for r in engine.search("international cooperation", 5, "hybrid")]

# 二号采集及 Task 2 更新数据库后，显式重建索引
engine.reload()

# 开发时也可以单独读取 JSON
json_engine = SearchEngine.from_json("data/news.json")
```

三种模式名称与网页一致：`bm25`、`lsa`、`hybrid`。融合权重固定为 `0.7 / 0.3`。返回字段、`rank` 从 1 开始、`to_dict()` 和 `stats()` 的必需键全部保留。

使用演示库启动**团队原有**网页：

macOS / Linux：

```bash
SCUT_NEWS_DB=data/search_demo.db python run_web.py
```

Windows PowerShell：

```powershell
$env:SCUT_NEWS_DB = (Resolve-Path data/search_demo.db).Path
python run_web.py
```

环境变量须在进程启动前设置，让搜索和原网页详情页读取同一数据库。如果使用正式 `data/scut_news.db`，直接运行 `python run_web.py`。完整演示包只交付三号职责代码，网页启动器和页面仍使用团队仓库里的版本。

## 5. 测试与效果评估

```bash
python -m unittest discover -v
python evaluate_search.py

# 在完整团队仓库根目录运行，需已有 Flask 和有效数据库
python tools/check_web_integration.py --expect-articles 119 --full-corpus
```

已执行的验收记录见 `docs/VALIDATION.md`。固定评估集包含 22 条有答案查询、2 条无答案查询，报告 Precision@5、Recall@5、MRR@5、nDCG@5、MAP@5 及耗时。结果见 `evaluation/RESULTS.md`；逐条排名和分级标签由 `python evaluate_search.py` 重新生成 `evaluation/results.json`（该文件不入库）。

相关性标签由独立 AI 子任务在查看搜索实现与排名前，依据新闻全文编写，尚未经人类双人复核。它是**初步、由语料启发的评估集**，不能当作盲测或真实用户准确率。全文标题回查验证的是数据覆盖率，也不能代替准确率。

## 6. 算法及边界

- 共享清洗和英文分词，保留原始标题、日期、链接；保守处理英文复数、大小写和 HTML 实体。
- 倒排索引按词找到候选文档，标题词频权重为正文的 3 倍，再用带长度归一化的 BM25 排序。
- LSA 使用 TF-IDF 单词/双词特征及最多 48 维 SVD 潜在空间。小语料采用文档 Gram 矩阵得到精确 thin SVD；超过 500 篇时使用随机截断 SVD。
- 融合分为 `0.7 × (BM25 / 本次最大BM25) + 0.3 × LSA余弦`；低于 0.15 的 LSA 余弦不单独作为相关命中。
- 检索结果包含命中上下文、原词形高亮列表及两路分数，供网页直接使用。
- 数据更新使用 `reload()`。新索引建立失败时旧索引继续可用；变化提示覆盖 SQLite WAL。

LSA 是浅层统计语义相似度，不是 LLM 或预训练 embedding；不能可靠理解否定、复杂推理或中英跨语言查询。与问题共享词的无关文章仍可能出现，分数不表示“回答正确的概率”。这是新闻检索模块，不生成事实性回答。

内存索引随进程复用，重启时从数据重新构建，不加载 pickle。`stats()` 返回跳过行数、原因、数据指纹、模式和耗时，可帮助排查旧库、空正文及缺失依赖。

实现和贡献说明（英文，可供八号整理报告）：`docs/MEMBER3_IMPLEMENTATION.md`。
