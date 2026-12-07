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
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter

# 让 print 的内容立刻显示在屏幕上。
# 有些终端 / IDE / 重定向到文件时，Python 会先把输出攒在缓冲区里，
# 看起来就像"程序没反应"，加上这一句就能马上看到进度。
try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

# 如果 import 到这一行都没报错，说明 requests / beautifulsoup4 都装好了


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


# ------------------------------------------------------------
# TLS 兼容处理（这个网站的"脾气"，详见代码后面的注释）
# ------------------------------------------------------------

def make_legacy_ssl_context():
    """创建一个"允许老式加密套件"的 SSL 上下文。

    背景：scut.edu.cn 的服务器只支持 AES256-SHA 这类比较老的加密套件。
    Python 3.10 以后自带的 OpenSSL 3 默认安全等级是 2，会拒绝这种套件，
    于是请求直接报错：
        SSLError: [SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] handshake failure
    把安全等级降到 1 就能正常握手（浏览器和 curl 本来就是允许的）。
    """
    context = ssl.create_default_context()
    context.set_ciphers("DEFAULT:@SECLEVEL=1")
    return context


class LegacyTLSAdapter(HTTPAdapter):
    """让 requests 用上面那个宽松的 SSL 上下文来建立连接。

    requests 在不同版本里选择 SSL 上下文的方式不同，所以这里两个方法都写：
        - build_connection_pool_key_attributes：requests >= 2.32 走这里
        - init_poolmanager：老版本 requests 走这里
    """

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        host_params, pool_kwargs = super().build_connection_pool_key_attributes(
            request, verify, cert
        )
        pool_kwargs["ssl_context"] = make_legacy_ssl_context()
        # 用了自定义 ssl_context 之后，这些参数会冲突，去掉
        for key in ("cert_reqs", "ca_certs", "ca_cert_dir"):
            pool_kwargs.pop(key, None)
        return host_params, pool_kwargs

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = make_legacy_ssl_context()
        super().init_poolmanager(*args, **kwargs)


def build_session():
    """创建一个 Session 对象，好处是可以复用网络连接，速度更快。"""
    session = requests.Session()
    session.headers.update(HEADERS)
    session.mount("https://", LegacyTLSAdapter())   # 换掉默认的 TLS 处理方式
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

# 新闻列表的 HTML 结构（用 F12 从真实网页里看到的）：
#
#   <div class="right-nr column-news-list">        <- 整个列表的容器
#     <div class="news-item item-1 clearfix">      <- 一条新闻
#       <div class="item-meta meta-img"><a href="..." title="..."><img></a></div>
#       <div class="item-meta news_title"><a href="..." title="...">标题</a></div>
#       <div class="item-meta news_text">摘要文字</div>
#       <div class="news_meta">十一月 30, 2026</div>
#     </div>
#     ...
#   </div>
NEWS_LIST_SELECTOR = "div.right-nr.column-news-list"
NEWS_ITEM_SELECTOR = "div.news-item"


def parse_list_page(html, seen):
    """从一页列表页的 HTML 里解析出新闻条目。

    参数 seen 是"已经出现过的相对链接"集合，用来去重。

    返回列表，每个元素是字典：
        {"url": 绝对网址, "title": 标题, "meta": 日期原文, "summary": 摘要}
    """
    soup = BeautifulSoup(html, "html.parser")
    results = []

    container = soup.select_one(NEWS_LIST_SELECTOR)   # 找到新闻列表容器

    if container is not None:
        # ---- 正常情况：按真实结构，一条一条解析 ----
        for item in container.select(NEWS_ITEM_SELECTOR):
            # 标题链接在 div.news_title 里面（外层还有一个只有图片的链接）
            a_tag = item.select_one("div.news_title a")
            if a_tag is None:
                a_tag = item.find("a", href=ARTICLE_URL_PATTERN)
            if a_tag is None or "href" not in a_tag.attrs:
                continue

            href = a_tag["href"]
            if href in seen:
                continue
            seen.add(href)

            # 日期在 div.news_meta 里，例如 "十一月 30, 2026"
            date_tag = item.select_one("div.news_meta")
            meta_text = date_tag.get_text(" ", strip=True) if date_tag else ""

            # 列表页本身就带一段摘要，正好可以当备用
            summary_tag = item.select_one("div.news_text")
            summary = summary_tag.get_text(" ", strip=True) if summary_tag else ""

            results.append({
                "url": urljoin(BASE_URL, href),
                "title": (a_tag.get("title") or a_tag.get_text(strip=True)).strip(),
                "meta": meta_text,
                "summary": summary,
            })

    else:
        # ---- 兜底情况：网页改版了，就退回到"按链接规律找，并排除导航栏" ----
        for a_tag in soup.find_all("a", href=ARTICLE_URL_PATTERN):
            href = a_tag["href"]
            if href in seen or is_navigation_link(a_tag):
                continue
            seen.add(href)

            block = a_tag.find_parent("div", class_=re.compile("news-item|item-box")) \
                or a_tag.find_parent("li") or a_tag.parent
            meta_text = block.get_text(" ", strip=True) if block else ""

            results.append({
                "url": urljoin(BASE_URL, href),
                "title": (a_tag.get("title") or a_tag.get_text(strip=True)).strip(),
                "meta": meta_text,
                "summary": "",
            })

    return results


def is_navigation_link(a_tag):
    """判断一个 <a> 是不是在导航栏里（导航栏里也有文章链接，要排除掉）。"""
    for parent in a_tag.parents:
        if parent.name in ("nav", "header", "footer"):
            return True
        classes = " ".join(parent.get("class") or [])
        if any(word in classes for word in ("menu", "ernav", "navigation", "offcanvas")):
            return True
    return False


def collect_article_links(session, target_count):
    """翻列表页，收集最新的 target_count 篇文章的链接。

    列表页一页大约 12 条，抓 50 篇需要翻 5 页。

    返回每个元素的字典：
        {"url": 绝对网址, "title": 标题, "meta": 日期原文, "summary": 摘要}
    """
    links = []       # 收集到的结果
    seen = set()     # 已经见过的链接，用来去重
    page_number = 1

    while page_number <= MAX_PAGES and len(links) < target_count:
        url = list_page_url(page_number)
        html = download_page(session, url)
        if html is None:
            break                       # 这一页下载失败，就不再往后翻了

        page_items = parse_list_page(html, seen)

        # 只保留到目标数量为止
        need = target_count - len(links)
        links.extend(page_items[:need])

        print(f"    列表第 {page_number} 页：新增 {min(len(page_items), need)} 条，"
              f"累计 {len(links)} 条")

        if not page_items:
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
    """找文章标题：优先用列表页给的标题，其次是网页里的 <h1> / <title>。"""
    if title_from_list:
        return title_from_list

    # 这个网站的文章页没有 <h1>，所以 <title> 是主要兜底
    for css_selector in ["h1", "div.article-title", "title"]:
        tag = soup.select_one(css_selector)
        if tag:
            text = tag.get_text(" ", strip=True)
            # 去掉 <title> 里常见的站名后缀，例如 "xxx - South China University of Technology"
            text = re.sub(
                r"\s*[-–|]\s*(SCUT|South China University of Technology).*$",
                "", text, flags=re.IGNORECASE,
            ).strip()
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


def parse_article(html, url, title_from_list, meta_text, summary_from_list=""):
    """把一篇网页的 HTML 解析成一篇结构化的文章（字典）。"""
    soup = BeautifulSoup(html, "html.parser")

    title = find_title(soup, title_from_list)
    date = find_date(soup, meta_text)
    content = extract_content(soup)      # 注意：这个函数会删标签，所以放在最后调用

    # 摘要：优先取正文第一行；正文没抓到时就用列表页上那段简介
    summary = content.split("\n")[0][:200] if content else summary_from_list[:200]
    if not content and summary_from_list:
        content = summary_from_list      # 至少别让这条记录完全没内容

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

    # 允许临时指定抓几篇，用来快速测试网络是否通：
    #     python src/crawler.py 3   ← 只抓 3 篇
    #     python src/crawler.py     ← 抓满 50 篇
    target_count = TARGET_COUNT
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        target_count = int(sys.argv[1])

    # 开头先报一下自己是谁、要干什么，确认程序真的跑起来了
    print("=" * 60)
    print("SCUT 英文新闻爬虫")
    print(f"  目标网站：{LIST_URL}")
    print(f"  目标篇数：{target_count}")
    print(f"  保存位置：{DATA_DIR}")
    print("=" * 60)

    # 1. 读取已经下载过的文章
    old_articles = load_saved_articles()
    downloaded_urls = {article["url"] for article in old_articles}
    print(f"[信息] 本地已有 {len(old_articles)} 篇文章")

    session = build_session()

    # 2. 从列表页收集最近 50 篇文章的链接
    print(f"\n[第 1 步] 收集列表页链接（目标 {target_count} 篇）...")
    print(f"         正在请求：{list_page_url(1)}")
    links = collect_article_links(session, target_count)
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
    try:
        for index, item in enumerate(todo, start=1):
            article_id = url_to_id(item["url"])
            raw_file = RAW_DIR / f"{article_id}.html"

            # 4.1 如果原始网页已经存在，就直接读本地文件，不再联网（也算一种"已下载"）
            if raw_file.exists():
                html = raw_file.read_text(encoding="utf-8")
                source = "本地"
            else:
                # 下载前先把这一行打出来，这样即使网络卡住，
                # 你也能看出程序是停在哪一篇上，而不是"没反应"
                print(f"    [{index}/{len(todo)}] 正在下载：{item['url']}")
                html = download_page(session, item["url"])
                if html is None:
                    print(f"    [{index}/{len(todo)}] 跳过（下载失败）")
                    continue
                raw_file.write_text(html, encoding="utf-8")
                source = "网络"

            # 4.2 解析这一篇
            article = parse_article(
                html, item["url"], item["title"], item["meta"],
                item.get("summary", ""),
            )
            new_articles.append(article)

            # 正文为空说明解析规则没匹配上，提醒一下方便排查
            warning = "" if article["content"] else "   <-- 警告：正文为空"
            print(f"    [{index}/{len(todo)}] {source}  {article['date']}  "
                  f"{article['title'][:45]}{warning}")

            # 4.3 只有真的联网了才需要休息一下
            if source == "网络":
                sleep_a_moment()
    except KeyboardInterrupt:
        # 按了 Ctrl+C：把已经下好的部分保存下来，不要白跑
        print("\n[中断] 收到 Ctrl+C，先保存已经下载的部分 ...")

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
