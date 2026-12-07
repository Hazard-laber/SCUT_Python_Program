# -*- coding: utf-8 -*-
"""
环境自检脚本（爬虫跑不动的时候先运行这个）
================================================================

用法：
    python src/check_env.py

它会一项一项检查：
    1. Python 版本对不对
    2. requests / beautifulsoup4 有没有装
    3. 域名能不能解析（DNS）
    4. 能不能连上学校网站（HTTPS）
    5. 能不能从列表页解析出新闻条目
    6. 能不能打开一篇文章并解析出标题和正文

每一项都会打印 [OK] 或 [FAIL]，最后给出结论。

注意：这里直接复用 crawler.py 里的 build_session()，
      所以检查用的 TLS 设置、请求头、解析规则，和正式爬虫完全一致。
"""

import socket
import sys
import time
from urllib.parse import urljoin

print("=" * 60)
print("SCUT 爬虫环境自检")
print("=" * 60)

# ------------------------------------------------------------
# 1. Python 版本
# ------------------------------------------------------------
print(f"\n[1] Python 版本：{sys.version.split()[0]}")
print(f"    解释器路径：{sys.executable}")
if sys.version_info < (3, 8):
    print("    [警告] 版本太老，建议升级到 3.8 以上")
else:
    print("    [OK]")

# ------------------------------------------------------------
# 2. 依赖库
# ------------------------------------------------------------
print("\n[2] 检查依赖库 ...")
libs_ok = True
try:
    import requests
    print(f"    [OK] requests {requests.__version__}")
except ImportError:
    libs_ok = False
    print("    [FAIL] 没装 requests")
    print("           解决办法： pip install requests")

try:
    from bs4 import BeautifulSoup
    import bs4
    print(f"    [OK] beautifulsoup4 {bs4.__version__}")
except ImportError:
    libs_ok = False
    print("    [FAIL] 没装 beautifulsoup4")
    print("           解决办法： pip install beautifulsoup4")

if not libs_ok:
    print("\n结论：先把上面的库装好，再重新运行本脚本。")
    sys.exit(1)

# 复用爬虫里的配置和会话（含 TLS 兼容处理）
#
# 注意：crawler.py 需要由负责 Task 1 的同学实现。
# 本脚本只用到它里面这几个名字：
#     c.LIST_URL、c.build_session()、c.parse_list_page()、c.parse_article()
# 如果实现方式不同，直接改这个文件即可，check_env 不属于对外契约。
try:
    import crawler as c
except ModuleNotFoundError:
    print("\n[跳过] src/crawler.py 还没有实现，无法继续检查网络与解析。")
    print("       本脚本会复用它的 build_session / parse_list_page / parse_article，")
    print("       请先完成 Task 1（见 README 的「Task 1」一节），")
    print("       或者按自己的实现方式修改本文件后再运行。")
    sys.exit(0)

# ------------------------------------------------------------
# 3. DNS 解析
# ------------------------------------------------------------
print("\n[3] 检查域名解析 ...")
host = "www.scut.edu.cn"
try:
    ip = socket.gethostbyname(host)
    print(f"    [OK] {host} -> {ip}")
except Exception as error:
    print(f"    [FAIL] 无法解析 {host}：{error}")
    print("           可能是没联网，或者 DNS 有问题")

# ------------------------------------------------------------
# 4. HTTPS 连接 + 下载列表页
# ------------------------------------------------------------
print(f"\n[4] 下载列表页：{c.LIST_URL}")
session = c.build_session()          # 和爬虫用同一个会话（含 TLS 兼容）
start = time.time()
try:
    response = session.get(c.LIST_URL, timeout=(5, 20))
    response.encoding = "utf-8"
    cost = time.time() - start
    print(f"    [OK] 状态码 {response.status_code}，"
          f"大小 {len(response.text)} 字符，耗时 {cost:.1f} 秒")

    if response.status_code != 200:
        print("    [警告] 不是 200，可能被网站拦截了")
except Exception as error:
    cost = time.time() - start
    print(f"    [FAIL] 请求失败（{cost:.1f} 秒后）：{type(error).__name__}: {error}")
    print("           常见原因：没有外网 / 公司或校园网代理 / 防火墙拦截")
    print("           先用浏览器打开这个网址试试能不能访问")
    sys.exit(1)

# ------------------------------------------------------------
# 5. 能否从列表页解析出新闻条目
# ------------------------------------------------------------
print("\n[5] 从列表页解析新闻条目 ...")
items = c.parse_list_page(response.text, set())

if items:
    print(f"    [OK] 解析出 {len(items)} 条新闻，前 3 条：")
    for item in items[:3]:
        print(f"         {item['meta']:<18} {item['title'][:50]}")
else:
    print("    [FAIL] 一条都没解析出来，说明网页结构变了")
    print("           请打开网页按 F12 检查，修改 crawler.py 里的")
    print("           NEWS_LIST_SELECTOR / NEWS_ITEM_SELECTOR")
    sys.exit(1)

# ------------------------------------------------------------
# 6. 能否打开一篇文章并解析出标题和正文
# ------------------------------------------------------------
print("\n[6] 试抓一篇文章 ...")
article_url = items[0]["url"]
print(f"    {article_url}")
try:
    detail = session.get(article_url, timeout=(5, 20))
    detail.encoding = "utf-8"

    article = c.parse_article(
        detail.text, article_url, items[0]["title"], items[0]["meta"],
        items[0]["summary"],
    )
    print(f"    [OK] 标题：{article['title'][:60]}")
    print(f"    [OK] 日期：{article['date']}")
    print(f"    [{'OK' if article['content'] else '警告'}] 正文长度：{len(article['content'])}")

    if len(article["content"]) < 150:
        print("    [警告] 正文偏短，可能没有匹配到正文容器")
        print("           打开 data/raw/<id>.html 检查 div.wp_articlecontent 是否存在")
except Exception as error:
    print(f"    [FAIL] 文章打不开：{type(error).__name__}: {error}")

# ------------------------------------------------------------
print("\n" + "=" * 60)
print("自检结束。如果 1~6 都是 [OK]，直接运行： python src/crawler.py")
print("=" * 60)
