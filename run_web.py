# -*- coding: utf-8 -*-
"""
信息检索网页 —— 启动入口
================================

用法（必须在项目根目录执行）：

    python run_web.py

然后浏览器打开 http://127.0.0.1:5000

为什么要走这个文件而不是 `python src/web/app.py`：
    直接运行 src/web/app.py 时，Python 把 src/web 当成 sys.path[0]，
    项目根目录不在里面，`from src.search import ...` 会报
    ModuleNotFoundError。用本文件启动，sys.path[0] 就是项目根目录。

想换端口：
    python run_web.py 8000
"""

import sys

from src.web.app import app


def _say(line: str) -> None:
    """打印一行启动信息。

    Windows 上终端编码五花八门（GBK / UTF-8 / 重定向到管道），
    中文很容易变乱码甚至抛 UnicodeEncodeError 打断启动，
    所以启动横幅一律用 ASCII，保证任何终端都能正常显示。
    """
    try:
        print(line)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode("ascii"))


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    # 预热索引：避免第一个真实请求承担 100ms 左右的建索引开销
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


if __name__ == "__main__":
    main()
