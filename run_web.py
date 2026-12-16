# -*- coding: utf-8 -*-
"""
信息检索网页 —— 启动入口
================================

用法（必须在项目根目录执行）：

    python run_web.py            # 默认 5000 端口
    python run_web.py 8000       # 换端口

然后浏览器打开 http://127.0.0.1:<端口>

------------------------------------------------------------------
启动前会先检查运行所需模块。当前仓库里 Task 2（清洗入库）和
Task 3（检索）留空给队友实现，所以现在直接启动会看到一份模块清单，
告诉你缺什么、去 README 哪一节看契约。
------------------------------------------------------------------

接线关系：
    run_web.py  →  src/web/app.py  →  src/search.py  →  data/scut_news.db

为什么要有这个入口文件：
    直接 `python src/web/app.py` 时，Python 把 src/web 当成 sys.path[0]，
    项目根目录不在搜索路径里，`from src.search import ...` 会报
    ModuleNotFoundError。用本文件启动，sys.path[0] 就是项目根目录。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# (路径, 名称, 是否运行必需, README 章节)
MODULES = [
    ("src/crawler.py",        "Task 1  网页采集",  False, "四、Task 1"),
    ("src/build_database.py", "Task 2  清洗入库",  False, "3.4 入库契约"),
    ("src/search.py",         "Task 3  索引检索",  True,  "五、Task 3"),
    ("src/web/app.py",        "Task 4  网页界面",  True,  "六、Task 4"),
]


def _say(line: str = "") -> None:
    """打印一行；终端编码不支持中文时退化为 ASCII，避免启动被打断。"""
    try:
        print(line)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode("ascii"))


def _module_report() -> bool:
    """打印模块清单，返回运行必需的模块是否齐全。"""
    _say("  模块状态：")
    ready = True
    for path, name, required, section in MODULES:
        exists = (ROOT / path).exists()
        if required and not exists:
            ready = False
        tag = "[就绪]" if exists else "[缺失]"
        need = "运行必需" if required else "非运行必需"
        _say(f"    {tag} {path:<24} {name}  ({need})")
        if not exists and required:
            _say(f"           接口契约见 README「{section}」")
    return ready


def _not_ready(missing: str) -> int:
    _say("=" * 64)
    _say("  SCUT English News Search  -  IR Web Interface")
    _say("=" * 64)
    _say(f"  [未就绪] 缺少模块：{missing}")
    _say("")
    _module_report()
    _say("")
    _say("  数据已就绪：data/news.json（50 篇）、data/scut_news.db（50 条）")
    _say("  补齐上面标记为「运行必需」的模块后，重新执行 python run_web.py 即可。")
    _say("=" * 64)
    return 1


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000

    try:
        from src.web.app import app
    except ModuleNotFoundError as error:
        missing = str(error).split("'")[1] if "'" in str(error) else str(error)
        return _not_ready(missing)

    # 预热索引：避免第一个真实请求承担约 100ms 的建索引开销
    from src.search import get_engine

    info = get_engine().stats()
    lsa = "enabled" if info["lsa_enabled"] else "disabled (BM25 only)"

    _say("=" * 64)
    _say("  SCUT English News Search  -  IR Web Interface")
    _say(f"  corpus : {info['articles']} articles  ({info['date_min']} ~ {info['date_max']})")
    _say(f"  LSA    : {lsa}")
    _say(f"  url    : http://127.0.0.1:{port}")
    _say(f"  LAN    : http://<本机局域网IP>:{port}  (监听 0.0.0.0)")
    _say("  stop   : Ctrl+C")
    _say("=" * 64)

    app.run(host="0.0.0.0", port=port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
