# -*- coding: utf-8 -*-
"""
Task 1：SCUT 英文新闻采集（src/crawler.py）
================================================================

按 README「四、Task 1 采集契约」实现：

  * 从 list.htm 开始翻页，直到某页 404 / 没有文章链接为止；
  * 只解析新闻容器 div.right-nr.column-news-list 里的条目；
  * 按 article_id 去重（同一篇在列表里会出现“标题 + 缩略图”两个链接）；
  * 只下载没采过的：先看 news.json 的 url，再看 data/raw/<id>.html；
  * 与已有 news.json 合并、按 url 去重、按 date 倒序、indent=2 写回；
  * 串行请求，间隔 1~2 秒；单篇失败跳过；Ctrl+C 时先保存已抓部分；
  * 从正文容器 div.wp_articlecontent 提取文章配图，写入 images（列表）
    和 image（首图，便于前端直接展示）；已有文章可从 data/raw 离线补齐。

用法：
    python src/crawler.py              # 抓取所有尚未采集的新闻（首次约 70 篇）
    python src/crawler.py 3            # 调试：本次最多抓 3 篇新文章
    python src/crawler.py --backfill   # 不联网，给已有文章补齐 images/image

输出：
    data/news.json
    data/raw/<article_id>.html
"""

from __future__ import annotations

import json
import random
import re
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter

# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
BASE_URL = "https://www.scut.edu.cn"
LIST_URL = BASE_URL + "/en/Newsw/list.htm"

# 列表页结构：外层容器 → 每条新闻
NEWS_LIST_SELECTOR = "div.right-nr.column-news-list"
NEWS_ITEM_SELECTOR = "div.news-item"

# 文章链接：/en/2026/1201/c640a61055/page.htm
ARTICLE_URL_PATTERN = re.compile(r"/en/\d{4}/\d{4}/c\d+a\d+/page\.htm$")

SLEEP_RANGE = (1.0, 2.0)
TIMEOUT = (5, 20)
MAX_PAGES = 200          # 安全上限，正常流程由页面 404 决定结束

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
NEWS_FILE = DATA_DIR / "news.json"

MONTHS_EN = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
MONTHS_CN = {
    "一月": 1, "二月": 2, "三月": 3, "四月": 4, "五月": 5, "六月": 6,
    "七月": 7, "八月": 8, "九月": 9, "十月": 10, "十一月": 11, "十二月": 12,
}


# --------------------------------------------------------------------------- #
# 一、网络层
# --------------------------------------------------------------------------- #
class LegacyTLSAdapter(HTTPAdapter):
    """学校站点只支持 AES256-SHA 等老式套件，OpenSSL 3 默认安全等级会拒绝握手。"""

    def init_poolmanager(self, *args, **kwargs):
        context = ssl.create_default_context()
        context.set_ciphers("DEFAULT:@SECLEVEL=1")
        if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
            context.options |= ssl.OP_LEGACY_SERVER_CONNECT
        kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


def build_session() -> requests.Session:
    """check_env.py 会复用这个函数，所以 TLS/请求头只在这里配一次。"""
    session = requests.Session()
    session.mount("https://", LegacyTLSAdapter())
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": LIST_URL,
        }
    )
    return session


def sleep_a_moment() -> None:
    time.sleep(random.uniform(*SLEEP_RANGE))


def list_page_url(page: int) -> str:
    """第 1 页 list.htm，之后 list2.htm、list3.htm……"""
    return LIST_URL if page == 1 else f"{BASE_URL}/en/Newsw/list{page}.htm"


def article_id(url: str) -> str:
    """从 URL 里取 c640a61055 这样的编号。"""
    match = re.search(r"/(c\d+a\d+)/page\.htm$", url)
    return match.group(1) if match else url.rstrip("/").rsplit("/", 1)[-1]


# --------------------------------------------------------------------------- #
# 二、解析层
# --------------------------------------------------------------------------- #
def parse_date(text: str | None) -> str | None:
    if not text:
        return None
    text = text.strip()

    match = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if match:
        year, month, day = match.groups()
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"

    match = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    if match:
        year, month, day = match.groups()
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"

    match = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", text)
    if match and match.group(1).lower() in MONTHS_EN:
        month, day, year = match.groups()
        return f"{int(year):04d}-{MONTHS_EN[month.lower()]:02d}-{int(day):02d}"

    match = re.search(r"([一二三四五六七八九十]{1,3})月\s*(\d{1,2}),?\s*(\d{4})", text)
    if match and f"{match.group(1)}月" in MONTHS_CN:
        month, day, year = match.groups()
        return f"{int(year):04d}-{MONTHS_CN[month + '月']:02d}-{int(day):02d}"

    return None


def parse_list_page(html: str, seen: set) -> list[dict]:
    """解析一页列表。

    seen 是“本页已出现过的 article_id”集合，用来去掉重复链接
    （同一篇文章在列表里会出现标题和缩略图两个 <a>）。

    返回：[{url, id, title, meta, summary}, ...]
    """
    soup = BeautifulSoup(html, "html.parser")
    container = soup.select_one(NEWS_LIST_SELECTOR)
    items = container.select(NEWS_ITEM_SELECTOR) if container else []

    results: list[dict] = []

    def add_item(anchor, date_text: str = "", summary: str = "") -> None:
        href = anchor.get("href")
        if not href:
            return
        url = urljoin(BASE_URL, href)
        aid = article_id(url)
        if aid in seen:
            return
        seen.add(aid)
        results.append(
            {
                "url": url,
                "id": aid,
                "title": (anchor.get("title") or anchor.get_text(strip=True)).strip(),
                "meta": date_text,
                "summary": summary,
            }
        )

    if items:
        for item in items:
            anchor = item.select_one("div.news_title a")
            if anchor is None:
                anchor = item.find("a", href=ARTICLE_URL_PATTERN)
            if anchor is None:
                continue
            date_node = item.select_one("div.news_meta")
            summary_node = item.select_one("div.news_text")
            add_item(
                anchor,
                date_node.get_text(" ", strip=True) if date_node else "",
                summary_node.get_text(" ", strip=True) if summary_node else "",
            )
        return results

    # 兜底：网页结构变了，按链接规律找，排除导航/页脚
    for anchor in soup.find_all("a", href=ARTICLE_URL_PATTERN):
        if any(
            parent.name in ("nav", "header", "footer")
            or any(word in " ".join(parent.get("class") or [])
                   for word in ("menu", "navigation", "offcanvas"))
            for parent in anchor.parents
        ):
            continue
        block = anchor.find_parent("div")
        text = block.get_text(" ", strip=True) if block else ""
        add_item(anchor, text, text)

    return results


def find_title(soup: BeautifulSoup, title_from_list: str) -> str:
    if title_from_list:
        return title_from_list
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
        title = re.sub(
            r"\s*[-–|]\s*(SCUT|South China University of Technology).*$",
            "",
            title,
            flags=re.IGNORECASE,
        )
        return title.strip()
    return ""


def find_date(soup: BeautifulSoup, meta_text: str) -> str | None:
    found = parse_date(meta_text)
    if found:
        return found
    for meta in soup.find_all("meta"):
        key = (meta.get("name") or meta.get("property") or "").lower()
        if key in ("date", "pubdate", "publishdate", "article:published_time"):
            found = parse_date(meta.get("content", ""))
            if found:
                return found
    return None


def tidy(text: str) -> str:
    text = text.replace("\u200b", "").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def find_content_node(soup: BeautifulSoup):
    """定位正文容器：优先 div.wp_articlecontent，否则找段落最多的 div。"""
    for bad in soup(["script", "style", "noscript", "iframe", "form"]):
        bad.decompose()

    node = soup.select_one("div.wp_articlecontent")
    if node is not None:
        return node

    best, best_len = None, 0
    for div in soup.find_all("div"):
        length = sum(len(p.get_text(strip=True)) for p in div.find_all("p", recursive=False))
        if length > best_len:
            best, best_len = div, length
    return best if best_len > 150 else None


def text_from_node(node) -> str:
    """把正文容器里的段落拼成纯文本，段落之间用换行分隔。"""
    paragraphs = [p.get_text(" ", strip=True) for p in node.find_all("p")]
    paragraphs = [p for p in paragraphs if p]
    text = "\n".join(paragraphs) if paragraphs else node.get_text("\n", strip=True)
    return tidy(text)


def images_from_node(node, page_url: str) -> list[str]:
    """提取正文容器里的图片，转成绝对 URL 并去重。"""
    images: list[str] = []
    for img in node.find_all("img"):
        src = (img.get("src") or img.get("data-src") or img.get("original-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        absolute = urljoin(page_url, src)
        if absolute not in images:
            images.append(absolute)
    return images


def extract_content(soup: BeautifulSoup) -> str:
    node = find_content_node(soup)
    if node is None:
        return ""
    return text_from_node(node)


def parse_article(html: str, url: str, title_from_list: str,
                  meta_text: str, summary_from_list: str = "") -> dict:
    """解析文章页，返回数据契约里的字段，含 images 与 image（首图）。"""
    soup = BeautifulSoup(html, "html.parser")

    title = find_title(soup, title_from_list)
    date = find_date(soup, meta_text)
    node = find_content_node(soup)
    content = text_from_node(node) if node is not None else ""
    images = images_from_node(node, url) if node is not None else []

    summary = content.split("\n")[0][:200] if content else (summary_from_list or "")[:200]
    if not content:
        content = summary_from_list or ""      # 至少别让记录完全没内容

    return {
        "id": article_id(url),
        "url": url,
        "title": title,
        "date": date,
        "content": content,
        "summary": summary,
        "images": images,
        "image": images[0] if images else None,
        "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def backfill_images(records: list[dict]) -> int:
    """用 data/raw/<id>.html 离线给已有记录补齐 images / image。

    已有 HTML 缓存时不需要联网；返回处理过的文章数。
    """
    updated = 0
    for record in records:
        if not record.get("url"):
            continue
        raw_file = RAW_DIR / f"{record.get('id', '')}.html"
        if not raw_file.exists():
            continue
        soup = BeautifulSoup(raw_file.read_text(encoding="utf-8"), "html.parser")
        node = find_content_node(soup)
        images = images_from_node(node, record["url"]) if node is not None else []
        record["images"] = images
        record["image"] = images[0] if images else None
        updated += 1
    return updated


# --------------------------------------------------------------------------- #
# 三、存储与合并
# --------------------------------------------------------------------------- #
def load_news() -> list[dict]:
    if not NEWS_FILE.exists():
        return []
    try:
        return json.loads(NEWS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def save_news(records: list[dict]) -> None:
    """按契约：date 倒序（None 当空串），indent=2，ensure_ascii=False。"""
    records = sorted(records, key=lambda item: item.get("date") or "", reverse=True)
    NEWS_FILE.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def merge_records(existing: list[dict], new_records: list[dict]) -> list[dict]:
    """按 url 去重合并；已有记录优先，不会被覆盖。"""
    merged = {record["url"]: record for record in existing}
    for record in new_records:
        merged.setdefault(record["url"], record)
    return list(merged.values())


# --------------------------------------------------------------------------- #
# 四、主流程
# --------------------------------------------------------------------------- #
def crawl(max_new: int | None = None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    existing = load_news()
    existing_urls = {record["url"] for record in existing}
    existing_ids = {record["id"] for record in existing}
    print(f"[信息] 本地已有 {len(existing)} 篇")

    session = build_session()
    new_records: list[dict] = []
    site_ids: set[str] = set()
    pages = 0
    interrupted = False

    try:
        for page in range(1, MAX_PAGES + 1):
            url = list_page_url(page)
            try:
                response = session.get(url, timeout=TIMEOUT)
                if response.status_code == 404:
                    print(f"[信息] 第 {page} 页返回 404，列表结束")
                    break
                response.raise_for_status()
                response.encoding = "utf-8"
            except requests.RequestException as error:
                print(f"[警告] 第 {page} 页请求失败：{error}")
                break

            page_items = parse_list_page(response.text, set())
            if not page_items:
                print(f"[信息] 第 {page} 页没有文章链接，列表结束")
                break

            pages = page
            site_ids.update(item["id"] for item in page_items)
            print(f"[信息] 第 {page} 页：{len(page_items)} 篇（累计站点 {len(site_ids)} 篇）")

            for item in page_items:
                if item["id"] in existing_ids:
                    continue

                raw_file = RAW_DIR / f"{item['id']}.html"
                if raw_file.exists():
                    html = raw_file.read_text(encoding="utf-8")
                    source = "本地"
                else:
                    try:
                        detail = session.get(item["url"], timeout=TIMEOUT)
                        detail.raise_for_status()
                        detail.encoding = "utf-8"
                        html = detail.text
                    except requests.RequestException as error:
                        print(f"[警告] 跳过 {item['url']}：{error}")
                        continue
                    raw_file.write_text(html, encoding="utf-8")
                    source = "网络"
                    sleep_a_moment()

                record = parse_article(
                    html, item["url"], item["title"], item["meta"], item["summary"]
                )
                new_records.append(record)
                existing_ids.add(record["id"])
                print(f"    [{source}] {record['date']} {record['title'][:60]}")

                if max_new is not None and len(new_records) >= max_new:
                    print(f"[信息] 已达到本次上限 {max_new} 篇，停止")
                    break

            if max_new is not None and len(new_records) >= max_new:
                break
            sleep_a_moment()

    except KeyboardInterrupt:
        interrupted = True
        print("\n[中断] 收到 Ctrl+C，先把已抓到的部分保存 ...")

    merged = merge_records(existing, new_records)
    backfill_images(merged)
    save_news(merged)

    print("\n" + "=" * 50)
    print(f"列表 {pages} 页 / 站点 {len(site_ids)} 篇 / "
          f"本次新增 {len(new_records)} 篇 / 当前总计 {len(merged)} 篇")
    print("=" * 50)
    if interrupted:
        print("[提示] 已保存中断前抓到的新文章；下次运行会继续补。")


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in ("--backfill", "-b"):
        records = load_news()
        count = backfill_images(records)
        save_news(records)
        with_images = sum(1 for record in records if record.get("images"))
        print(f"[完成] 离线补齐 {count} 篇：有图片 {with_images}/{len(records)} 篇")
        return 0

    max_new = None
    if len(sys.argv) > 1:
        try:
            max_new = int(sys.argv[1])
        except ValueError:
            print("参数必须是数字：python src/crawler.py 3（或 --backfill）")
            return 1
    crawl(max_new)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
