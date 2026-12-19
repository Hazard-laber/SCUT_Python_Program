# -*- coding: utf-8 -*-
"""SCUT 英文新闻检索系统 —— 源码包。

模块分工（详见项目根目录 README.md）：

    crawler.py          Task 1 网页采集            【已完成】
    build_database.py   Task 2 文本清洗与入库       【已完成】
    search.py           Task 3 索引与检索           【已完成】
    semantic.py         拓展：Sentence-BERT 语义检索（ONNX）
    web/                Task 4 用户交互             【已完成，界面仍可打磨】
    news_categories.py  拓展：新闻分类
    query_understanding.py 拓展：查询理解（时间/否定/同义/拼写）
    summarize.py        拓展：自动摘要（抽取式 TextRank）
    check_env.py        环境自检（依赖 crawler.py）

数据契约在 data/ 下：news.json（120 篇）、raw/<id>.html、scut_news.db（119 条）。
任何实现都必须遵守 README 里写明的字段与函数签名，否则其它模块接不上。

运行：python run_web.py  →  http://127.0.0.1:5000
"""
