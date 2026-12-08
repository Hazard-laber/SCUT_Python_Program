#!/usr/bin/env python3
"""将二号 news.json 制作为搜索演示数据库；不修改源 JSON。

This is an optional bridge for testing Task 3 before the team's Task 2 is ready.
The default output is data/search_demo.db, so the team's database is untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]

SCHEMA = """
CREATE TABLE news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id TEXT UNIQUE,
    title TEXT NOT NULL,
    date TEXT,
    url TEXT NOT NULL UNIQUE,
    content TEXT NOT NULL,
    summary TEXT,
    word_count INTEGER,
    crawled_at TEXT,
    stored_at TEXT
);
CREATE INDEX idx_news_date ON news(date);
CREATE INDEX idx_news_title ON news(title);
"""


class _TextParser(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "section", "article", "tr"}
    HIDDEN = {"script", "style", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self.HIDDEN:
            self.hidden += 1
        elif not self.hidden and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def clean_text(value: str) -> str:
    """去HTML、实体、零宽字符，兼容二号数据里的字面反斜杠 n。"""
    value = unicodedata.normalize("NFKC", html.unescape(value))
    value = value.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    value = re.sub(r"[\u200b-\u200d\u2060\ufeff]", "", value)
    parser = _TextParser()
    parser.feed(value)
    parser.close()
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)


def _valid_date(value: object) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def read_records(input_path: Path) -> tuple[list[dict], dict]:
    raw = input_path.read_bytes()
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, list):
        raise ValueError("Expected a JSON array of news records.")
    accepted: list[dict] = []
    seen_urls: set[str] = set()
    seen_ids: set[str] = set()
    issues: list[str] = []
    duplicates = 0
    invalid_dates = 0
    stored_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            issues.append(f"record {index}: expected an object")
            continue
        if any(not isinstance(item.get(key), str) for key in ("title", "content", "url")):
            issues.append(f"record {index}: title/content/url must be strings")
            continue
        title = clean_text(item["title"]).replace("\n", " ")
        content = clean_text(item["content"])
        url = item["url"].strip()
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme in {"http", "https"} and bool(parsed.netloc)
        except ValueError:
            valid_url = False
        if not title or not content or not valid_url:
            issues.append(f"record {index}: empty title/content or invalid HTTP(S) URL")
            continue
        if url in seen_urls:
            duplicates += 1
            continue
        article_id = item.get("article_id") or item.get("id")
        if not isinstance(article_id, str) or not article_id.strip():
            match = re.search(r"c\d+a\d+", parsed.path)
            article_id = match.group() if match else "url_" + hashlib.sha256(url.encode()).hexdigest()[:16]
        article_id = article_id.strip()
        if article_id in seen_ids:
            issues.append(f"record {index}: article_id {article_id!r} conflicts with another URL")
            continue
        published = _valid_date(item.get("date"))
        if item.get("date") and published is None:
            invalid_dates += 1
        summary = item.get("summary")
        summary = clean_text(summary).replace("\n", " ") if isinstance(summary, str) else ""
        summary = (summary or content.split("\n", 1)[0])[:200]
        crawled_at = item.get("crawled_at")
        crawled_at = crawled_at if isinstance(crawled_at, str) else None
        accepted.append({
            "article_id": article_id, "title": title, "date": published,
            "url": url, "content": content, "summary": summary,
            "word_count": len(re.findall(r"[A-Za-z][A-Za-z'-]*", content)),
            "crawled_at": crawled_at, "stored_at": stored_at,
        })
        seen_urls.add(url)
        seen_ids.add(article_id)
    accepted.sort(key=lambda row: (row["date"] or "", row["article_id"]), reverse=True)
    report = {
        "source": str(input_path.resolve()), "source_sha256": hashlib.sha256(raw).hexdigest(),
        "input_records": len(payload), "written": len(accepted), "duplicates": duplicates,
        "skipped": len(issues), "invalid_dates_set_null": invalid_dates,
        "issues": issues, "stored_at_timezone": "UTC",
    }
    return accepted, report


def prepare_database(input_path: Path, output_path: Path, replace: bool = False) -> dict:
    """先在同目录建立完整临时数据库，再原子发布；失败保留既有数据库。"""
    input_path, output_path = input_path.resolve(), output_path.resolve()
    if input_path == output_path:
        raise ValueError("Input and output must be different files.")
    if output_path.exists() and not replace:
        raise FileExistsError(f"Output exists: {output_path}; use --replace to replace it explicitly.")
    records, report = read_records(input_path)
    if not records:
        raise ValueError("No valid records; no database was written.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=".search-data-", suffix=".db", dir=output_path.parent)
    os.close(handle)
    temp_path = Path(temp_name)
    try:
        with sqlite3.connect(temp_path) as connection:
            connection.executescript(SCHEMA)
            connection.executemany(
                "INSERT INTO news (article_id,title,date,url,content,summary,word_count,crawled_at,stored_at) "
                "VALUES (:article_id,:title,:date,:url,:content,:summary,:word_count,:crawled_at,:stored_at)",
                records,
            )
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("SQLite integrity check failed.")
        # link is an exclusive, atomic publication in the no-overwrite case.
        if replace:
            os.replace(temp_path, output_path)
        else:
            os.link(temp_path, output_path)
            temp_path.unlink()
    finally:
        temp_path.unlink(missing_ok=True)
    report["output"] = str(output_path)
    report["replaced"] = replace
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "search_demo.db")
    parser.add_argument("--replace", action="store_true", help="Explicitly replace an existing output database")
    args = parser.parse_args(argv)
    try:
        report = prepare_database(args.input, args.output, args.replace)
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
