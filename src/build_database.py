# -*- coding: utf-8 -*-
"""
把爬到的新闻存成 SQLite 数据库（Task 2 的第一步：文本处理 + 结构化存储）
================================================================

这个程序做什么：
    1. 读取 data/news.json（爬虫的输出）
    2. 对每篇文章做文本处理：去掉残留的 HTML 标签、还原 HTML 实体、
       清理零宽字符和多余空白、按段落整理、统计词数
    3. 提取四个核心字段：标题、发表日期、正文、原文链接
       （并做校验：标题不能空、日期必须是 YYYY-MM-DD、链接必须是 http(s)）
    4. 写入 data/scut_news.db 的 news 表

为什么用 SQLite：
    - Python 自带 sqlite3，不用装任何东西
    - 单文件数据库 data/scut_news.db，拷贝/提交都很方便
    - 后面做检索时可以写 SQL 直接查询、排序、建索引

怎么运行（在项目根目录 final_program 下）：
    python src/build_database.py

运行后：
    data/scut_news.db     ← 数据库文件
    表 news              ← 50 条新闻记录

可以重复运行：url 是唯一键，重复执行只会更新，不会产生重复记录。
"""

import html
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

# ============================================================
# 一、配置区
# ============================================================

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
NEWS_JSON = DATA_DIR / "news.json"        # 爬虫的输出
DATABASE_FILE = DATA_DIR / "scut_news.db" # 要生成的数据库


# ============================================================
# 二、文本处理
# ============================================================

# 匹配 HTML 标签，例如 <p>、</div>、<a href="...">
HTML_TAG_RE = re.compile(r"<[^>]+>")

# 各种"看不见"的空白：普通空格、制表符、不换行空格、零宽空格、BOM
BLANK_RE = re.compile(r"[ \t\u00a0\u200b\u200c\u200d\ufeff]+")

# 发布日期必须是 2026-11-30 这种格式
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 统计英文单词用
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'-]*")


def clean_text(text):
    """文本清洗：把一段文字整理成干净、可直接入库的样子。

    做了四件事：
        1. html.unescape：把 &amp; &nbsp; &quot; 这类实体还原成真正的字符
        2. 去掉残留的 HTML 标签（有些摘要里会带 <span> 之类）
        3. 把各种奇怪空白统一成一个普通空格
        4. 整理换行：去掉每行首尾空格，连续空行合并
    """
    if not text:
        return ""

    text = html.unescape(text)          # &amp; -> &  ，&nbsp; -> 空格
    text = HTML_TAG_RE.sub(" ", text)   # <p>hello</p> -> hello
    text = BLANK_RE.sub(" ", text)      # 一堆空白 -> 一个空格

    # 按行处理：去掉每行首尾空格，丢掉空行，再拼回去
    lines = [line.strip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def clean_title(title):
    """清洗标题：去标签、合并空白。"""
    title = clean_text(title)
    title = BLANK_RE.sub(" ", title)    # 标题里不要换行
    title = title.replace("\n", " ")
    return title.strip()


def clean_date(date_text):
    """清洗日期：只接受 YYYY-MM-DD，其他情况返回 None。"""
    if not date_text:
        return None
    date_text = date_text.strip()
    return date_text if DATE_RE.match(date_text) else None


def count_words(text):
    """统计英文单词数（中文站点用不上，但课程项目里是常见字段）。"""
    return len(WORD_RE.findall(text or ""))


def make_summary(content, limit=200):
    """取正文第一段当摘要，超长截断。"""
    if not content:
        return ""
    first_paragraph = content.split("\n")[0].strip()
    if len(first_paragraph) > limit:
        return first_paragraph[:limit] + "..."
    return first_paragraph


# ============================================================
# 三、从 JSON 里提取四个核心字段
# ============================================================

def extract_record(article):
    """把一个 JSON 对象清洗成一条数据库记录；数据不合格就返回 None。

    要提取的字段：
        title   标题
        date    发表日期
        content 正文
        url     原文链接
    """
    url = (article.get("url") or "").strip()
    title = clean_title(article.get("title", ""))
    date = clean_date(article.get("date"))
    content = clean_text(article.get("content", ""))

    # ---- 校验：这四条是"必须存在"的 ----
    if not url.startswith("http"):
        return None                     # 链接不合法
    if len(title) < 5:
        return None                     # 标题太短，多半没抓到
    if not content:
        return None                     # 正文为空，入库没意义

    return {
        "article_id": (article.get("id") or "").strip(),
        "title": title,
        "date": date,
        "url": url,
        "content": content,
        "summary": make_summary(content),
        "word_count": count_words(content),
        "crawled_at": article.get("crawled_at", ""),
        "stored_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ============================================================
# 四、SQLite 相关
# ============================================================

# 建表语句：
#   url 设成 UNIQUE，既保证不重复，也让程序可以反复运行
#   article_id 也设 UNIQUE，双重保险
CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS news (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT UNIQUE,
    title       TEXT NOT NULL,
    date        TEXT,
    url         TEXT NOT NULL UNIQUE,
    content     TEXT NOT NULL,
    summary     TEXT,
    word_count  INTEGER,
    crawled_at  TEXT,
    stored_at   TEXT
);
"""

CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_news_date  ON news(date);
CREATE INDEX IF NOT EXISTS idx_news_title ON news(title);
"""

# INSERT OR REPLACE：如果 url 已存在，就覆盖旧记录，不会插重复
INSERT_SQL = """
INSERT OR REPLACE INTO news
    (article_id, title, date, url, content, summary, word_count, crawled_at, stored_at)
VALUES
    (:article_id, :title, :date, :url, :content, :summary, :word_count, :crawled_at, :stored_at);
"""


def open_database():
    """打开（不存在就创建）数据库，并建好表和索引。"""
    conn = sqlite3.connect(DATABASE_FILE)
    conn.execute(CREATE_TABLE_SQL)
    for statement in CREATE_INDEX_SQL.strip().split(";"):
        if statement.strip():
            conn.execute(statement)
    conn.commit()
    return conn


def save_records(conn, records):
    """把记录批量写进数据库，返回实际写入的条数。"""
    before = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]

    conn.executemany(INSERT_SQL, records)   # executemany：一次插多条，比循环快
    conn.commit()

    after = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    return after - before                   # 新增了多少条（覆盖旧记录不算新增）


# ============================================================
# 五、主流程
# ============================================================

def main():
    print("=" * 60)
    print("把新闻写入 SQLite 数据库")
    print(f"  数据来源：{NEWS_JSON}")
    print(f"  数据库：  {DATABASE_FILE}")
    print("=" * 60)

    # 1. 读爬虫的输出
    if not NEWS_JSON.exists():
        print(f"\n[错误] 找不到 {NEWS_JSON}")
        print("       请先运行爬虫： python src/crawler.py")
        sys.exit(1)

    with open(NEWS_JSON, "r", encoding="utf-8") as file:
        articles = json.load(file)
    print(f"\n[第 1 步] 读取到 {len(articles)} 篇文章")

    # 2. 逐篇做文本处理 + 字段提取
    print("[第 2 步] 文本清洗与字段提取 ...")
    records = []
    skipped = []
    for article in articles:
        record = extract_record(article)
        if record is None:
            skipped.append(article.get("title") or article.get("url") or "（无标题）")
        else:
            records.append(record)

    print(f"          成功 {len(records)} 篇，跳过 {len(skipped)} 篇"
          f"（标题为空 / 正文为空 / 日期或链接不合法）")
    for title in skipped[:5]:
        print(f"          跳过：{title[:60]}")

    if not records:
        print("[错误] 没有可以入库的记录，请检查 news.json 的内容")
        sys.exit(1)

    # 3. 写数据库
    print("[第 3 步] 写入 SQLite ...")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = open_database()
    added = save_records(conn, records)
    print(f"          本次新增 {added} 条，覆盖更新 {len(records) - added} 条")

    # 4. 统计一下，确认数据真的进去了
    total = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    first_date, last_date = conn.execute(
        "SELECT MIN(date), MAX(date) FROM news"
    ).fetchone()
    avg_words = conn.execute("SELECT AVG(word_count) FROM news").fetchone()[0] or 0
    no_date = conn.execute("SELECT COUNT(*) FROM news WHERE date IS NULL").fetchone()[0]

    print("\n[完成] 数据库统计")
    print(f"          总记录数：{total}")
    print(f"          日期范围：{first_date} ～ {last_date}")
    print(f"          平均词数：{avg_words:.0f}")
    print(f"          日期缺失：{no_date} 条")

    # 5. 打印最新的 5 条，肉眼确认
    print("\n[预览] 最新的 5 条：")
    rows = conn.execute("""
        SELECT date, word_count, title
        FROM news
        ORDER BY date DESC
        LIMIT 5
    """).fetchall()
    for date, word_count, title in rows:
        print(f"          {date}  {word_count:>5} 词  {title[:55]}")

    conn.close()
    print(f"\n[完成] 数据库文件：{DATABASE_FILE}")


if __name__ == "__main__":
    main()
