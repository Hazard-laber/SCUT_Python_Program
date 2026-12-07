# -*- coding: utf-8 -*-
"""
SCUT 英文新闻爬虫（课程项目 Task 1）
================================================================

这个程序做什么：
    1. 打开新闻列表页 https://www.scut.edu.cn/en/Newsw/list.htm
       自动翻页（list.htm -> list2.htm -> list3.htm ...），收集最近的 50 条新闻链接。
    2. 先检查 data/news.json 里已经下载过哪些文章，下载过的直接跳过（防止重复下载）。
    3. 逐篇下载文章，解析出 标题 / 日期 / 正文，保存到 data/news.json。
       同时把每篇文章的原始网页另存到 data/raw/ 下，方便以后调试或离线重新解析。

怎么运行（在项目根目录 final_program 下打开命令行）：
    pip install -r requirements.txt
    python src/crawler.py

输出文件：
    data/news.json     所有已下载的新闻（一个列表，每个元素是一篇文章）
    data/raw/xxx.html  每篇文章的原始网页

说明：
    - 请求之间会随机停顿 1~2 秒，避免给学校网站造成压力（作业要求里也写了这一点）。
    - 程序可以重复运行：第二次运行会自动跳过已经下载过的文章。
"""

import json
import random
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


# ============================================================
# 一、配置区：需要调整的东西都在这里
# ============================================================

BASE_URL = "https://www.scut.edu.cn"          # 网站根地址
LIST_URL = BASE_URL + "/en/Newsw/list.htm"    # 新闻列表第一页

TARGET_COUNT = 50        # 一共要下载多少篇文章
MAX_PAGES = 10           # 最多翻多少页列表（防止死循环）
SLEEP_RANGE = (1.0, 2.0) # 每次请求后随机等待多少秒

# 伪装成普通浏览器的请求头（不带 User-Agent 容易被网站当成爬虫拒绝）
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": LIST_URL,
}

# 文章链接的规律，例如：/en/2026/1201/c640a61055/page.htm
# 用"链接规律"来识别文章，比写死 class 名字更稳（网页改版也不容易失效）
ARTICLE_URL_PATTERN = re.compile(r"/en/\d{4}/\d{4}/c\d+a\d+/page\.htm$")

# 文件路径：以本文件所在位置为准，所以从哪个目录运行都能找到 data 文件夹
PROJECT_DIR = Path(__file__).resolve().parent.parent  # .../final_program
DATA_DIR = PROJECT_DIR / "data"                       # 数据文件夹
RAW_DIR = DATA_DIR / "raw"                            # 原始 HTML 文件夹
NEWS_FILE = DATA_DIR / "news.json"                    # 最终数据文件


# ============================================================
# 二、小工具函数
# ============================================================

def list_page_url(page_number):
    """返回新闻列表第 page_number 页的网址。

    第 1 页:  /en/Newsw/list.htm
    第 2 页:  /en/Newsw/list2.htm
    第 3 页:  /en/Newsw/list3.htm
    """
    if page_number <= 1:
        return LIST_URL
    return f"{BASE_URL}/en/Newsw/list{page_number}.htm"


def sleep_a_moment():
    """随机睡 1~2 秒，做一个"有礼貌"的爬虫。"""
    time.sleep(random.uniform(SLEEP_RANGE[0], SLEEP_RANGE[1]))


def build_session():
    """创建一个 Session 对象，好处是可以复用网络连接，速度更快。"""
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def download_page(session, url):
    """下载一个网页，返回网页的 HTML 文本；失败就返回 None。

    这里做了三件事：
        1. 设置超时时间（不设置的话，网络卡住程序会一直等下去）
        2. raise_for_status()：如果服务器返回 4xx/5xx 错误码，直接抛出异常
        3. 把编码固定成 utf-8，防止中文乱码
    """
    try:
        response = session.get(url, timeout=(5, 20))
        response.raise_for_status()
        response.encoding = "utf-8"
        return response.text
    except requests.RequestException as error:
        print(f"    [警告] 下载失败：{url}")
        print(f"           原因：{error}")
        return None


def url_to_id(url):
    """从文章网址里取出一个编号，用来给原始 HTML 文件命名。

    /en/2026/1201/c640a61055/page.htm  ->  c640a61055
    """
    match = re.search(r"/c(\d+)a(\d+)/page\.htm", url)
    if match:
        return f"c{match.group(1)}a{match.group(2)}"
    return url.rstrip("/").split("/")[-2]   # 万一网址格式变了，用倒数第二段


# ============================================================
# 三、第一步：从列表页收集文章链接
# ============================================================

def collect_article_links(session, target_count):
    """翻列表页，收集最新的 target_count 篇文章的链接。

    列表页上每条新闻的结构大致是：
        <li>
          <a href="/en/2026/1201/c640a61055/page.htm" title="标题">标题</a>
          <span>十一月 30, 2026</span>
        </li>

    返回一个列表，每个元素是字典：
        {"url": 绝对网址, "title": 列表页上的标题, "meta": 列表页上这条的整段文字}
    """
    links = []       # 收集到的结果
    seen = set()     # 已经见过的链接，用来去重（同一篇文章在列表页可能出现两次）
    page_number = 1

    while page_number <= MAX_PAGES and len(links) < target_count:
        url = list_page_url(page_number)
        html = download_page(session, url)
        if html is None:
            break                       # 这一页下载失败，就不再往后翻了

        soup = BeautifulSoup(html, "html.parser")

        # find_all 用正则匹配 href 属性，只留下符合文章规律的 <a> 标签
        new_links = 0
        for a_tag in soup.find_all("a", href=ARTICLE_URL_PATTERN):
            href = a_tag["href"]

            # 去重：已经出现在前面的页面里了
            if href in seen:
                continue
            seen.add(href)

            # 标题优先用 title 属性（有些 <a> 里面只有图片，没有文字）
            title = a_tag.get("title") or a_tag.get_text(strip=True) or ""

            # 找到这条新闻外层的 <li>，从里面取出日期文字
            li_tag = a_tag.find_parent("li")
            if li_tag is None and a_tag.parent is not None:
                li_tag = a_tag.parent.parent    # 万一不是 li 结构，往上退两层再试
            meta_text = li_tag.get_text(" ", strip=True) if li_tag else ""

            links.append({
                "url": urljoin(BASE_URL, href),   # 相对路径转成完整网址
                "title": title.strip(),
                "meta": meta_text,
            })
            new_links += 1

            if len(links) >= target_count:
                break

        print(f"    列表第 {page_number} 页：新增 {new_links} 条，累计 {len(links)} 条")

        if new_links == 0:
            break                       # 这一页没有新链接，说明已经翻到底了

        page_number += 1
        sleep_a_moment()

    return links


# ============================================================
# 四、第二步：解析单篇文章（标题 / 日期 / 正文）
# ============================================================

# 中文月份 -> 数字，因为列表页的日期写成 "十一月 30, 2026"
CHINESE_MONTH = {
    "一月": 1, "二月": 2, "三月": 3, "四月": 4, "五月": 5, "六月": 6,
    "七月": 7, "八月": 8, "九月": 9, "十月": 10, "十一月": 11, "十二月": 12,
}

# 英文月份 -> 数字，因为有些页面写成 "November 30, 2026"
ENGLISH_MONTH = {
    name: number for number, name in enumerate(
        ["january", "february", "march", "april", "may", "june",
         "july", "august", "september", "october", "november", "december"],
        start=1,
    )
}


def parse_date(text):
    """从一段文字里找出日期，统一转换成 "2026-11-30" 这种格式。

    支持的写法：
        2026-11-30 / 2026/11/30 / 2026年11月30日
        十一月 30, 2026
        November 30, 2026
    找不到就返回 None。
    """
    if not text:
        return None

    # 第 1 种：2026-11-30、2026/11/30、2026年11月30日
    match = re.search(r"(\d{4})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})", text)
    if match:
        year, month, day = match.groups()
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"

    # 第 2 种：十一月 30, 2026
    match = re.search(r"([一二三四五六七八九十]+月)\s*(\d{1,2})\s*[日,]?\s*,?\s*(\d{4})", text)
    if match and match.group(1) in CHINESE_MONTH:
        month, day, year = match.groups()
        return f"{int(year):04d}-{CHINESE_MONTH[month]:02d}-{int(day):02d}"

    # 第 3 种：November 30, 2026
    match = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", text)
    if match and match.group(1).lower() in ENGLISH_MONTH:
        month, day, year = match.groups()
        return f"{int(year):04d}-{ENGLISH_MONTH[month.lower()]:02d}-{int(day):02d}"

    return None


def find_title(soup, title_from_list):
    """找文章标题：优先用列表页给的标题，其次是网页里的 <h1>。"""
    if title_from_list:
        return title_from_list

    for css_selector in ["h1", "div.article-title", "title"]:
        tag = soup.select_one(css_selector)
        if tag:
            text = tag.get_text(" ", strip=True)
            if len(text) > 3:
                return text
    return "（无标题）"


def find_date(soup, meta_text):
    """找发布日期：先在列表页那行文字里找，再在网页的 meta 标签里找。"""
    date = parse_date(meta_text)
    if date:
        return date

    for meta_tag in soup.find_all("meta"):
        key = (meta_tag.get("name") or meta_tag.get("property") or "").lower()
        if key in ("date", "pubdate", "publishdate", "article:published_time"):
            date = parse_date(meta_tag.get("content", ""))
            if date:
                return date

    return None


def tidy_text(text):
    """把多余的空白字符整理干净：连续空格变一个，连续空行变一个空行。"""
    text = re.sub(r"[ \t\u00a0\u200b]+", " ", text)   # 空格、不换行空格、零宽空格
    text = re.sub(r"\n{3,}", "\n\n", text)            # 三个以上换行 -> 两个
    return text.strip()


def extract_content(soup):
    """提取文章正文。

    网页上有导航栏、页脚、联系方式等大量"垃圾文字"，
    所以先删掉这些标签，再去正文区域里按段落拼接。
    """
    # 1. 删掉肯定不要的标签（脚本、样式、导航、页头、页脚等）
    for bad_tag in soup([
        "script", "style", "noscript", "iframe", "form",
        "nav", "header", "footer", "aside",
    ]):
        bad_tag.decompose()          # decompose() = 从网页结构里彻底删除

    # 2. 按顺序尝试几种常见的"正文容器"名字，找到够长的一个就用它
    for css_selector in [
        "div.wp_articlecontent", "#wp_articlecontent",   # 这个网站常见
        "div.article", "div.news_content", "div.content", "article",
    ]:
        node = soup.select_one(css_selector)
        if node and len(node.get_text(strip=True)) > 150:
            return text_from_node(node)

    # 3. 兜底方案：谁里面的 <p> 段落文字最多，谁就是正文
    best_div = None
    best_length = 0
    for div in soup.find_all("div"):
        length = sum(
            len(p.get_text(strip=True))
            for p in div.find_all("p", recursive=False)
        )
        if length > best_length:
            best_div, best_length = div, length

    if best_div is not None and best_length > 150:
        return text_from_node(best_div)

    return ""


def text_from_node(node):
    """把一个标签里的所有 <p> 段落取出来，用换行连接成一个字符串。"""
    paragraphs = [p.get_text(" ", strip=True) for p in node.find_all("p")]
    text = "\n".join(p for p in paragraphs if p)

    if not text:                     # 没有 <p> 标签的话，就把整块文字取出来
        text = node.get_text("\n", strip=True)

    return tidy_text(text)


def parse_article(html, url, title_from_list, meta_text):
    """把一篇网页的 HTML 解析成一篇结构化的文章（字典）。"""
    soup = BeautifulSoup(html, "html.parser")

    title = find_title(soup, title_from_list)
    date = find_date(soup, meta_text)
    content = extract_content(soup)      # 注意：这个函数会删标签，所以放在最后调用

    # 摘要：取正文第一行，最多 200 个字
    summary = content.split("\n")[0][:200] if content else ""

    return {
        "id": url_to_id(url),
        "url": url,
        "title": title,
        "date": date,
        "content": content,
        "summary": summary,
        "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ============================================================
# 五、第三步：读写 data/news.json（防止重复下载的关键）
# ============================================================

def load_saved_articles():
    """读取已经下载过的文章。如果文件不存在，就返回空列表。"""
    if not NEWS_FILE.exists():
        return []

    try:
        with open(NEWS_FILE, "r", encoding="utf-8") as file:
            articles = json.load(file)
        return articles if isinstance(articles, list) else []
    except (json.JSONDecodeError, OSError) as error:
        print(f"[警告] 读取 {NEWS_FILE} 失败，当作没有下载过：{error}")
        return []


def save_articles(articles):
    """把所有文章写进 data/news.json。"""
    with open(NEWS_FILE, "w", encoding="utf-8") as file:
        # ensure_ascii=False 才能让中文正常显示，indent=2 让文件有缩进、方便阅读
        json.dump(articles, file, ensure_ascii=False, indent=2)


# ============================================================
# 六、主流程
# ============================================================

def main():
    # 0. 准备文件夹（不存在就自动创建）
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 读取已经下载过的文章
    old_articles = load_saved_articles()
    downloaded_urls = {article["url"] for article in old_articles}
    print(f"[信息] 本地已有 {len(old_articles)} 篇文章")

    session = build_session()

    # 2. 从列表页收集最近 50 篇文章的链接
    print(f"\n[第 1 步] 收集列表页链接（目标 {TARGET_COUNT} 篇）...")
    links = collect_article_links(session, TARGET_COUNT)
    if not links:
        print("[错误] 一个链接都没拿到，请检查网络或网址是否变了。")
        return
    print(f"[第 1 步] 完成，共拿到 {len(links)} 个文章链接")

    # 3. 检查哪些还没有下载过（这一步就是"防止重复下载"）
    todo = [item for item in links if item["url"] not in downloaded_urls]
    print(f"\n[第 2 步] 需要新下载 {len(todo)} 篇，"
          f"跳过已下载的 {len(links) - len(todo)} 篇")

    if not todo:
        print("[完成] 最近的文章都已经下载过了，不需要再爬。")
        return

    # 4. 一篇一篇下载、解析
    print("\n[第 3 步] 开始下载文章 ...")
    new_articles = []
    for index, item in enumerate(todo, start=1):
        article_id = url_to_id(item["url"])
        raw_file = RAW_DIR / f"{article_id}.html"

        # 4.1 如果原始网页已经存在，就直接读本地文件，不再联网（也算一种"已下载"）
        if raw_file.exists():
            html = raw_file.read_text(encoding="utf-8")
            source = "本地"
        else:
            html = download_page(session, item["url"])
            if html is None:
                print(f"    [{index}/{len(todo)}] 跳过：{item['url']}")
                continue
            raw_file.write_text(html, encoding="utf-8")
            source = "网络"

        # 4.2 解析这一篇
        article = parse_article(html, item["url"], item["title"], item["meta"])
        new_articles.append(article)

        # 正文为空说明解析规则没匹配上，提醒一下方便排查
        warning = "" if article["content"] else "   <-- 警告：正文为空"
        print(f"    [{index}/{len(todo)}] {source}  {article['date']}  "
              f"{article['title'][:45]}{warning}")

        # 4.3 只有真的联网了才需要休息一下
        if source == "网络":
            sleep_a_moment()

    # 5. 合并新旧数据，按日期从新到旧排序，保存
    all_articles = old_articles + new_articles
    all_articles.sort(key=lambda article: article.get("date") or "", reverse=True)
    save_articles(all_articles)

    print(f"\n[完成] 本次新增 {len(new_articles)} 篇，"
          f"现在共有 {len(all_articles)} 篇")
    print(f"[完成] 数据文件：{NEWS_FILE}")
    print(f"[完成] 原始网页：{RAW_DIR}")


if __name__ == "__main__":
    main()
