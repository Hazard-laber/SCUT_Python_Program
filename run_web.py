# -*- coding: utf-8 -*-
"""
信息检索网页 —— 启动入口
================================

用法（必须在项目根目录执行）：

    python run_web.py            # 默认 5000 端口
    python run_web.py 8000       # 换端口

然后浏览器打开 http://127.0.0.1:<端口>

------------------------------------------------------------------
现在这个文件还不能用，因为界面部分（Task 4）尚未实现。
------------------------------------------------------------------
它需要以下文件，由负责界面的同学按 README「Task 4 界面契约」补齐：

    src/web/app.py            必须导出 Flask 实例 app
    src/web/templates/        base.html / index.html / results.html /
                              detail.html / stats.html / 404.html
    src/web/static/           css / js

为什么要有这个入口文件：
    直接 `python src/web/app.py` 时，Python 把 src/web 当成 sys.path[0]，
    项目根目录不在搜索路径里，`from src.search import ...` 会报
    ModuleNotFoundError。用本文件启动，sys.path[0] 就是项目根目录。
"""

import sys


def _say(line: str) -> None:
    """打印一行信息；终端编码不支持中文时退化为 ASCII，避免启动被打断。"""
    try:
        print(line)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode("ascii"))


def _not_ready(reason: str) -> int:
    _say("=" * 60)
    _say("  SCUT English News Search  -  IR Web Interface")
    _say("=" * 60)
    _say(f"  [未就绪] {reason}")
    _say("")
    _say("  界面部分（Task 4）还没实现，需要补齐：")
    _say("    src/web/app.py        导出 Flask 实例 app")
    _say("    src/web/templates/    6 个 Jinja2 模板")
    _say("    src/web/static/       css 与 js")
    _say("")
    _say("  接口契约见 README.md 的「Task 4：User Interaction」一节。")
    _say("  依赖模块 src/search.py 若也没实现，需要先完成 Task 3。")
    _say("=" * 60)
    return 1


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000

    try:
        from src.web.app import app
    except ModuleNotFoundError as error:
        missing = str(error).split("'")[1] if "'" in str(error) else str(error)
        return _not_ready(f"缺少模块 {missing}")

    # 预热索引：避免第一个真实请求承担约 100ms 的建索引开销
    from src.search import get_engine

    info = get_engine().stats()
    lsa = "enabled" if info["lsa_enabled"] else "disabled (BM25 only)"

    _say("=" * 60)
    _say("  SCUT English News Search  -  IR Web Interface")
    _say(f"  corpus : {info['articles']} articles  ({info['date_min']} ~ {info['date_max']})")
    _say(f"  LSA    : {lsa}")
    _say(f"  url    : http://127.0.0.1:{port}")
    _say("  stop   : Ctrl+C")
    _say("=" * 60)

    app.run(host="127.0.0.1", port=port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
