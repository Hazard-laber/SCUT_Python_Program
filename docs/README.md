# docs/

报告相关材料放在这里，不参与程序运行。

## 截图（`screenshots/`）

> ⚠️ 这些图是**参考实现**（代码已移除）的界面效果图，作为 Task 4 的目标形态给负责界面的同学对照，
> 不是当前代码的运行结果。实现完成后建议用自己的截图替换。

全部用 Edge 无头模式（`--headless=new`）在 `http://127.0.0.1:8123` 上抓取，
宽度固定 1360 px，视口高度按页面内容调整，保证一屏能看到完整信息。

| 文件 | 页面 | 视口 | 内容要点 |
|---|---|---|---|
| `01-home.png` | `/` | 1360×1000 | 搜索框、示例查询、4 张语料概览卡、系统流水线 |
| `02-results.png` | `/search?q=clean energy` | 1360×1800 | 混合模式 32 条结果、关键词高亮、排名/得分、分页条 |
| `03-detail.png` | `/article/c640a60466` | 1360×1150 | 清洗后正文分段展示、元数据、原文链接、返回按钮 |
| `04-stats.png` | `/stats` | 1360×1000 | 按月发文量柱状图、三种模式说明、接口示例 |
| `05-results-bm25.png` | `/search?q=clean energy&mode=bm25` | 1360×1200 | 同一查询的纯 BM25 结果（仅 7 条），用于对比排序差异 |
| `06-empty.png` | `/search?q=nonexistentzzz` | 1360×800 | 空结果页的提示与建议 |

### 复现命令

```powershell
# 1. 起服务
python run_web.py 8123

# 2. 截图（Edge 路径按本机实际情况）
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
& $edge --headless=new --disable-gpu --hide-scrollbars `
        --user-data-dir="$env:TEMP\edge_prof" --window-size=1360,1800 `
        --virtual-time-budget=6000 `
        --screenshot="docs\screenshots\02-results.png" `
        "http://127.0.0.1:8123/search?q=clean%20energy"
```

> 注意：不要用 5060、5061 这类端口，Chromium 把它们列在不安全端口名单里，
> 会直接报 `net::ERR_UNSAFE_PORT`，页面根本加载不出来。

## 报告

| 文件 | 说明 |
|---|---|
| `报告.docx` / `报告.md` | 最终报告 |
| `architecture.png` | 架构图：crawler → build_database → search → web |
| `evaluation.md` | 12 条测试查询在三种模式下的 R@5 对比 |
