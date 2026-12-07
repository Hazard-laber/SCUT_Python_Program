# -*- coding: utf-8 -*-
"""SCUT 英文新闻检索系统 —— 源码包。

模块分工（详见项目根目录 README.md）：

    crawler.py          Task 1 网页采集            【待实现】
    build_database.py   Task 2 文本清洗与入库       【待实现】
    search.py           Task 3 索引与检索           【待实现】
    web/                Task 4 用户交互             【已实现，仍需调整】
    check_env.py        环境自检（依赖 crawler.py）

数据契约在 data/ 下：news.json、raw/<id>.html、scut_news.db（已备好 50 篇）。
任何实现都必须遵守 README 里写明的字段与函数签名，否则其它模块接不上。

运行顺序：Task 1 → 2 → 3 → 4，其中 2/3/4 可以并行开发（数据文件已在仓库内）。
"""
