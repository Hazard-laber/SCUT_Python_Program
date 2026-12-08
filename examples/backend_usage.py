#!/usr/bin/env python3
"""四号后端接入示例：python examples/backend_usage.py --db data/search_demo.db

现有网页使用的 SearchEngine/SearchResult/get_engine/search 接口保持兼容。
整个进程只创建一个引擎；更新数据库后显式 reload，不要每次请求重新建索引。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.search import SearchEngine  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "search_demo.db")
    parser.add_argument("--query", default="international cooperation")
    args = parser.parse_args()
    engine = SearchEngine(db_path=args.db)
    print("INDEX", json.dumps(engine.stats(), ensure_ascii=False, indent=2))
    for mode in ("bm25", "lsa", "hybrid"):
        # to_dict() 的普通字典可直接交给 Flask jsonify，或供网页渲染。
        rows = [result.to_dict() for result in engine.search(args.query, top_k=5, mode=mode)]
        print(mode.upper(), json.dumps(rows, ensure_ascii=False, indent=2))
    print("RELOADED", json.dumps(engine.reload(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
