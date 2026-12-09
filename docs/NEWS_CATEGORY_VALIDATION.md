# 新闻分类和统计验收

`data/news.json` 含 120 条原始记录。其中 `c640a58673`（Our history and mission: an image video）的标题存在，正文为空。`src/build_database.py` 按项目的清洗规则跳过这条记录。因此，新建的 `data/scut_news.db` 有 119 篇有效文章，检索索引和分类图表都以这 119 篇为准。

最初的 254 项集成检查在 `Kandi-1217/SCUT_Python_Program` 的 `feature/news-category-visualization` 本地工作区运行，使用该工作区的 `data/scut_news.db`。该分支基于团队提交 `414fbd032a9a5a41032b1b03abaa0a170ef6ada4`，其中已包含 `src/search.py`、`src/build_database.py` 和集成检查脚本。

## 从 PR 重跑

在新目录中检出 PR #3，使用 Python 3.10 或以上版本运行。入库脚本会从该版本的 `data/news.json` 新建数据库。

```text
git clone https://github.com/Hazard-laber/SCUT_Python_Program.git scut-pr3-review
cd scut-pr3-review
git fetch origin refs/pull/3/head
git switch --detach FETCH_HEAD
python -m pip install -r requirements.txt
python src/build_database.py
python tools/check_web_integration.py --expect-articles 119 --full-corpus
```

预期入库日志显示 120 条原始记录、1 条因正文为空跳过、119 篇成功入库。集成检查预期报告 `passed: true`、`database_articles: 119`、`indexed_articles: 119`、`known_item_coverage: 119` 和 `checks_passed: 254`。

运行 `python run_web.py` 后，可用下面三个页面核对分类功能。

- `/search?q=robot` 中，学生基金知识竞赛显示「教育」，羽毛球世界杯显示「校园活动」。对应的详情页显示相同标签。
- `/api/search?q=robot` 的 `results` 也返回 `category`，与网页上的标签一致。
- `/stats` 的类别分布以已入库的 119 篇为分母。类别标签采用中文，与网站的导航和统计界面一致。英文新闻标题和正文保留原文。
