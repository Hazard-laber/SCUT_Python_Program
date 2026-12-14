# -*- coding: utf-8 -*-
"""
任务 2：文本清洗与入库（Task 2: Data Cleaning and Text Processing）
====================================================================

把爬虫产出的 `data/news.json` 清洗后写入 SQLite（`data/scut_news.db`），
供 Task 3 的检索模块读取。

做三件事：
    1. 清洗：去 HTML 标签、还原 HTML 实体、删零宽字符、合并多余空白、整理段落
    2. 派生：摘要（正文第一段，最多 200 字符）、英文词数、入库时间
    3. 入库：按 url 幂等写入（重复运行条数不变），非法记录跳过并提示

运行（在项目根目录）：
    python src/build_database.py

输出：
    data/scut_news.db   表名 news，索引 idx_news_date / idx_news_title

约定（与 README 第 3.3 / 3.4 节一致）：
    - 表结构与字段含义不要改，检索模块和网页都依赖它
    - `url` 与 `article_id` 都是 UNIQUE，`INSERT ... ON CONFLICT(url) DO UPDATE` 保证幂等
    - `title` 或 `content` 为空的记录跳过；`date` 不是 YYYY-MM-DD 的存 NULL
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ============================================================
# 一、路径与常量
# ============================================================

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
NEWS_FILE = DATA_DIR / "news.json"
DATABASE_FILE = DATA_DIR / "scut_news.db"

SUMMARY_LIMIT = 200          # 摘要最多 200 字符
PARAGRAPH_SEP = "\n"         # 段落之间的分隔符

# 清理用的正则
SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>")
BLOCK_TAG_RE = re.compile(r"(?i)<\s*/?\s*(br|p|div|li|ul|ol|h[1-6]|tr|td|section|article)\b[^>]*>")
TAG_RE = re.compile(r"<[^>]{0,400}>")
ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
INLINE_WS_RE = re.compile(r"[ \t\u00a0\u3000]+")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\u2019-]*")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ARTICLE_ID_RE = re.compile(r"(c\d+a\d+)")

# ============================================================
# 二、建表语句
# ============================================================

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS news (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT UNIQUE,
    title       TEXT NOT NULL,
    date        TEXT,
    url         TEXT NOT NULL UNIQUE,
    content     TEXT NOT NULL,
    summary     TEXT,
    images      TEXT,
    image       TEXT,
    word_count  INTEGER,
    crawled_at  TEXT,
    stored_at   TEXT
);
"""

CREATE_INDEX_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_news_date  ON news(date);",
    "CREATE INDEX IF NOT EXISTS idx_news_title ON news(title);",
]

# ON CONFLICT(url) 而不是 INSERT OR REPLACE：
# 前者是原地更新（id 不变），后者是删除+插入（id 会涨），前者更适合"反复运行"。
UPSERT_SQL = """
INSERT INTO news
    (article_id, title, date, url, content, summary, images, image, word_count, crawled_at, stored_at)
VALUES
    (:article_id, :title, :date, :url, :content, :summary, :images, :image, :word_count, :crawled_at, :stored_at)
ON CONFLICT(url) DO UPDATE SET
    article_id = excluded.article_id,
    title      = excluded.title,
    date       = excluded.date,
    content    = excluded.content,
    summary    = excluded.summary,
    images     = excluded.images,
    image      = excluded.image,
    word_count = excluded.word_count,
    crawled_at = excluded.crawled_at,
    stored_at  = excluded.stored_at;
"""


# ============================================================
# 三、文本清洗
# ============================================================

def clean_text(raw: Any) -> str:
    """把一段可能带 HTML 的文本洗成纯文本，段落之间用 `\\n` 分隔。"""
    text = "" if raw is None else str(raw)

    # 1. 整块丢掉 script / style
    text = SCRIPT_STYLE_RE.sub(" ", text)
    # 2. 块级标签换成换行，避免 "<p>a</p><p>b</p>" 粘成 "ab"
    text = BLOCK_TAG_RE.sub("\n", text)
    # 3. 剩下的标签直接删
    text = TAG_RE.sub("", text)
    # 4. 还原实体（&amp; → &、&#39; → '），必须在删标签之后，
    #    否则 &lt;script&gt; 会被还原成真标签再被删除
    text = html.unescape(text)
    # 5. 删零宽字符和软连字符（网页正文里很常见，会让检索匹配失败）
    text = ZERO_WIDTH_RE.sub("", text)
    # 6. 统一换行符，逐行合并空白
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 7. NFC 归一化，避免同形不同码（全角/半角、组合字符）
    text = unicodedata.normalize("NFC", text)

    lines: List[str] = []
    for line in text.split("\n"):
        line = INLINE_WS_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return PARAGRAPH_SEP.join(lines)


def clean_title(raw: Any) -> str:
    """标题是单行文本，清完再去掉换行。"""
    return clean_text(raw).replace("\n", " ").strip()


def clean_date(raw: Any) -> Optional[str]:
    """只接受 YYYY-MM-DD 且是真实日期，其它一律返回 None。"""
    text = ("" if raw is None else str(raw)).strip()
    if not DATE_RE.match(text):
        return None
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    return text


def count_words(text: str) -> int:
    """英文词数：按字母开头的词计，忽略标点和数字。"""
    return len(WORD_RE.findall(text))


def make_summary(content: str, limit: int = SUMMARY_LIMIT) -> str:
    """摘要取正文第一段，超过 limit 截断（尽量在词边界处断）。"""
    first = content.split(PARAGRAPH_SEP)[0].strip() if content else ""
    if len(first) <= limit:
        return first
    cut = first[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:          # 别为了断词把摘要砍太短
        cut = cut[:space]
    return cut.rstrip(" ,;:.") + "…"


def extract_article_id(record: Dict[str, Any]) -> Optional[str]:
    """优先用 json 里的 id，没有就从 url 里正则提取。"""
    raw_id = (record.get("id") or "").strip()
    if raw_id:
        return raw_id
    match = ARTICLE_ID_RE.search(record.get("url") or "")
    return match.group(1) if match else None


def build_record(record: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """把一条 json 记录转成待入库的行；返回 (行 or None, 跳过原因)。"""
    if not isinstance(record, dict):
        return None, "不是对象"

    url = (record.get("url") or "").strip()
    if not url:
        return None, "缺少 url"

    article_id = extract_article_id(record)
    if not article_id:
        return None, "无法确定 article_id"

    title = clean_title(record.get("title"))
    if not title:
        return None, "标题为空"

    content = clean_text(record.get("content"))
    if not content:
        return None, "正文为空"

    raw_images = record.get("images") or []
    images: List[str] = []
    if isinstance(raw_images, list):
        for item in raw_images:
            value = str(item).strip()
            if value and value not in images:
                images.append(value)
    image = (record.get("image") or "").strip() or (images[0] if images else None)

    row = {
        "article_id": article_id,
        "title": title,
        "date": clean_date(record.get("date")),
        "url": url,
        "content": content,
        "summary": make_summary(content),
        "images": json.dumps(images, ensure_ascii=False),
        "image": image,
        "word_count": count_words(content),
        "crawled_at": (record.get("crawled_at") or "").strip() or None,
        "stored_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    return row, ""


# ============================================================
# 四、数据库
# ============================================================

def open_database(path: Path) -> sqlite3.Connection:
    """建库建表建索引，返回连接（调用方负责关闭）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(CREATE_TABLE_SQL)
    # 旧库没有配图列时自动补列（不影响已有数据与检索）
    columns = {row[1] for row in conn.execute("PRAGMA table_info(news)")}
    for column in ("images", "image"):
        if column not in columns:
            conn.execute(f"ALTER TABLE news ADD COLUMN {column} TEXT")
    for statement in CREATE_INDEX_SQL:
        conn.execute(statement)
    conn.commit()
    return conn


def count_rows(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]


# ============================================================
# 五、主流程
# ============================================================

def main() -> int:
    print("=" * 64)
    print("SCUT 英文新闻 —— 文本清洗与入库（Task 2）")
    print(f"  输入：{NEWS_FILE}")
    print(f"  输出：{DATABASE_FILE}")
    print("=" * 64)

    if not NEWS_FILE.exists():
        print(f"[错误] 找不到 {NEWS_FILE}，请先运行 python src/crawler.py")
        return 1

    try:
        with NEWS_FILE.open(encoding="utf-8") as file:
            raw_records = json.load(file)
    except json.JSONDecodeError as error:
        print(f"[错误] news.json 不是合法 JSON：{error}")
        return 1

    if not isinstance(raw_records, list):
        print("[错误] news.json 顶层应该是数组")
        return 1

    print(f"[信息] 读到 {len(raw_records)} 条原始记录")

    # ---------- 清洗 ----------
    rows: List[Dict[str, Any]] = []
    skipped: List[Tuple[str, str]] = []
    seen_urls: set = set()
    duplicates = 0

    for index, record in enumerate(raw_records, start=1):
        row, reason = build_record(record)
        if row is None:
            ident = record.get("id") if isinstance(record, dict) else f"#{index}"
            skipped.append((str(ident), reason))
            continue
        if row["url"] in seen_urls:
            duplicates += 1
            continue
        seen_urls.add(row["url"])
        rows.append(row)

    print(f"[清洗] 可入库 {len(rows)} 条，跳过 {len(skipped)} 条，重复 url {duplicates} 条")
    for ident, reason in skipped:
        print(f"        跳过 {ident}：{reason}")

    if not rows:
        print("[错误] 没有可入库的记录，数据库保持不变")
        return 1

    # ---------- 入库 ----------
    before = 0
    try:
        with contextlib.closing(open_database(DATABASE_FILE)) as conn:
            before = count_rows(conn)
            with conn:                      # 事务：批量写入，失败整体回滚
                conn.executemany(UPSERT_SQL, rows)
            after = count_rows(conn)
            invalid_dates = conn.execute(
                "SELECT COUNT(*) FROM news WHERE date IS NULL OR date = ''").fetchone()[0]
    except sqlite3.Error as error:
        print(f"[错误] 写入数据库失败：{error}")
        return 1

    # ---------- 汇总 ----------
    print()
    print("=" * 64)
    print(f"  入库前：{before} 条")
    print(f"  本批处理：{len(rows)} 条（跳过 {len(skipped)} 条）")
    print(f"  入库后：{after} 条（新增 {max(0, after - before)} 条，更新 {len(rows) - max(0, after - before)} 条）")
    print(f"  日期为空的记录：{invalid_dates} 条")
    print(f"  数据库：{DATABASE_FILE}")
    print("=" * 64)
    print("提示：重复运行本脚本不会产生重复记录（按 url 原地更新）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
