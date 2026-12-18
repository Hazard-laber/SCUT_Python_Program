# -*- coding: utf-8 -*-
"""
信息检索网页 —— 后端（Task 4: User Interaction）
=================================================

本文件只做一件事：把 search.py 的检索能力包装成 HTTP 服务。

    请求进  → 参数校验 → engine.search() → 排序 → 分页 → 转义/高亮 → 渲染

它不负责：
    采集清洗  → src/crawler.py、src/build_database.py
    打分算法  → src/search.py（BM25 + Sentence-BERT 混合）
    样式布局  → templates/ 与 static/

对外路由：
    GET /                    首页（搜索框 + 语料概览）
    GET /search              结果页  ?q=&mode=&sort=&page=&date_from=&date_to=
    GET /article/<id>        详情页（清洗后的正文）
    GET /stats               语料统计页
    GET /api/search          检索 JSON 接口 ?q=&mode=&sort=&page=
    GET /healthz             健康检查，返回文章数

启动方式见项目根目录的 run_web.py。
"""

from __future__ import annotations

import math
import re
import sqlite3
import time
from collections import Counter
from datetime import date as _date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from flask import Flask, abort, jsonify, render_template, request, url_for
from markupsafe import Markup, escape

from src.news_categories import classify_news
from src.query_understanding import beijing_today, merge_date_filters, parse_query, suggest_query
from src.search import date_query, lexical_weight, DATABASE_FILE, get_engine, tokenize
from src.summarize import get_summary_cache, split_sentences

# ============================================================
# 一、配置
# ============================================================

BASE_DIR = Path(__file__).resolve().parents[2]

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0          # 开发时别缓存静态文件

PER_PAGE = 10                # 每页结果条数
MAX_SCAN = 500               # 一次从检索层取多少条（语料只有 50 篇，等于全取）
MAX_QUERY_LEN = 120          # 查询词最长多少字符，超长直接截断
MAX_PAGES_SHOWN = 7          # 分页条最多显示几个页码

ALL_MODES = ("hybrid", "bm25", "sbert")
ALL_SORTS = ("relevance", "date")

MODE_LABELS = {
    "hybrid": "Hybrid: keyword matching + semantic similarity",
    "bm25": "BM25: keyword matching only",
    "sbert": "Sentence-BERT: compare the meaning of your query with headlines and article passages",
}
SORT_LABELS = {
    "relevance": "Relevance",
    "date": "Latest first",
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ============================================================
# 二、工具函数
# ============================================================

def _pick(value: Optional[str], allowed: Sequence[str], default: str) -> str:
    """白名单校验：用户乱传的 mode/sort 一律回落到默认值，绝不进 500 分支。"""
    return value if value in allowed else default


def _clean_query(raw: Optional[str]) -> str:
    """去掉首尾空白和连续空白，并截断到最大长度。"""
    text = (raw or "").strip()
    text = re.sub(r"\s+", " ", text)
    return text[:MAX_QUERY_LEN]


def _clean_date(raw: Optional[str]) -> Optional[str]:
    """只接受 YYYY-MM-DD，其它的当没传。"""
    text = (raw or "").strip()
    return text if DATE_RE.match(text) else None


def _pick_int(raw: Optional[str], default: int, low: int = 1, high: int = 10_000) -> int:
    try:
        value = int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return max(low, min(value, high))


def highlight(text: str, words: Sequence[str]) -> Markup:
    """把命中的词包成 <mark>。

    顺序很关键：先 escape 再插入标签。
    反过来的话用户查询里带 <script> 会被直接渲染成 HTML（XSS），
    或者文本里的 & 被二次转义成 &amp;。
    返回 Markup 是为了告诉 Jinja2 "这段已经安全，别再转义"。
    """
    html = str(escape(text or ""))
    for word in sorted({w for w in words if w}, key=len, reverse=True):
        html = re.sub(
            re.escape(word),
            lambda m: f"<mark>{m.group(0)}</mark>",
            html,
            flags=re.IGNORECASE,
        )
    return Markup(html)


def _page_items(page: int, pages: int) -> List[Optional[int]]:
    """生成分页条：[1, None, 4, 5, 6, None, 20]，None 表示省略号。"""
    if pages <= MAX_PAGES_SHOWN:
        return list(range(1, pages + 1))

    half = MAX_PAGES_SHOWN // 2
    start = max(2, page - half)
    end = min(pages - 1, start + MAX_PAGES_SHOWN - 3)
    start = max(2, end - (MAX_PAGES_SHOWN - 3))

    items: List[Optional[int]] = [1]
    if start > 2:
        items.append(None)
    items.extend(range(start, end + 1))
    if end < pages - 1:
        items.append(None)
    items.append(pages)
    return items


# ============================================================
# 三、核心业务：检索 → 过滤 → 排序 → 分页
# ============================================================

def run_search(
    query: str,
    mode: str = "hybrid",
    sort: str = "relevance",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    exclude: Optional[Sequence[str]] = None,
    prefer_recent: bool = False,
) -> List[Dict[str, Any]]:
    """调用检索模块并把结果整理成"可以直接渲染"的字典列表。

    注意：search.py 只暴露 top_k，没有 offset，
    所以这里一次性取全量，分页在内存里做。
    好处是检索模块的接口保持稳定，不需要为了翻页去改算法层。
    """
    if not query:
        return []

    engine = get_engine()
    results = engine.search(query, top_k=MAX_SCAN, mode=mode, exclude=list(exclude or []),
                            date_from=date_from, date_to=date_to)
    rows = [r.to_dict() for r in results]

    if sort == "date":
        rows.sort(key=lambda r: (r.get("date") or "", r.get("score", 0)), reverse=True)
    else:
        rows.sort(key=lambda r: r.get("score", 0), reverse=True)
        if prefer_recent:
            _apply_recency_boost(rows)
    return rows


def _apply_recency_boost(rows: List[Dict[str, Any]]) -> None:
    """Query says 'latest/recent': trade a little relevance for freshness.

    score = 0.7 * relevance_normalised + 0.3 * 2 ** (-age_days / 90).
    Only applied when the user did not explicitly sort by date.
    """
    if not rows:
        return
    today = beijing_today()
    top = max((r.get("score") or 0.0) for r in rows) or 1.0
    for row in rows:
        relevance = (row.get("score") or 0.0) / top
        freshness = 0.0
        if row.get("date"):
            try:
                age = (today - _date.fromisoformat(row["date"])).days
            except ValueError:
                age = None
            if age is not None and age >= 0:
                freshness = 2 ** (-age / 90)
        row["score"] = round(0.7 * relevance + 0.3 * freshness, 6)
    rows.sort(key=lambda r: r.get("score", 0), reverse=True)
    for index, row in enumerate(rows, 1):
        row["rank"] = index


def paginate(rows: List[Dict[str, Any]], page: int) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """返回 (当前页数据, 总数, 当前页, 总页数)。页码越界会自动夹到合法范围。"""
    total = len(rows)
    pages = max(1, math.ceil(total / PER_PAGE))
    page = max(1, min(page, pages))
    chunk = rows[(page - 1) * PER_PAGE: page * PER_PAGE]
    return chunk, total, page, pages


def fetch_article(article_id: str) -> Optional[sqlite3.Row]:
    """按 article_id 取一篇文章，找不到返回 None。"""
    conn = sqlite3.connect(str(DATABASE_FILE))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT article_id, title, date, url, content, summary, word_count, crawled_at, image "
            "FROM news WHERE article_id = ?",
            (article_id,),
        ).fetchone()
    finally:
        conn.close()


def categories_for_articles(article_ids: list[str]) -> dict[str, str]:
    if not article_ids:
        return {}

    placeholders = ", ".join("?" for _ in article_ids)
    conn = sqlite3.connect(str(DATABASE_FILE))
    try:
        rows = conn.execute(
            "SELECT article_id, title, content FROM news "
            f"WHERE article_id IN ({placeholders})",
            article_ids,
        )
        return {
            article_id: classify_news(title, content)
            for article_id, title, content in rows
        }
    finally:
        conn.close()


def images_for_articles(article_ids: List[str]) -> Dict[str, str]:
    """首图 URL 映射，给结果页缩略图用。"""
    if not article_ids:
        return {}
    placeholders = ", ".join("?" for _ in article_ids)
    conn = sqlite3.connect(str(DATABASE_FILE))
    try:
        rows = conn.execute(
            "SELECT article_id, image FROM news "
            f"WHERE article_id IN ({placeholders})",
            article_ids,
        )
        return {article_id: image for article_id, image in rows if image}
    finally:
        conn.close()


def summaries_for_articles(article_ids: List[str]) -> Dict[str, str]:
    """自动摘要：结果卡片用。走进程内缓存，同一篇只算一次。

    计算成本集中在第一次访问（单篇约 5~20 ms），之后直接命中缓存；
    绝不在每次请求里重新对整库做 TextRank。
    """
    if not article_ids:
        return {}
    return get_summary_cache().many(article_ids)


def monthly_counts() -> List[Dict[str, Any]]:
    """按月统计发文量，给 /stats 页画柱状图。"""
    conn = sqlite3.connect(str(DATABASE_FILE))
    try:
        rows = conn.execute(
            "SELECT substr(date, 1, 7) AS month, COUNT(*) AS n FROM news "
            "WHERE date IS NOT NULL AND date <> '' "
            "GROUP BY month ORDER BY month"
        ).fetchall()
    finally:
        conn.close()
    return [{"month": r[0], "count": r[1]} for r in rows]


def news_category_counts() -> Counter[str]:
    """Classify the complete corpus and count articles per category."""
    conn = sqlite3.connect(str(DATABASE_FILE))
    try:
        articles = conn.execute("SELECT title, content FROM news")
        return Counter(classify_news(title, content) for title, content in articles)
    finally:
        conn.close()


def home_stories(limit: int = 10) -> Dict[str, Any]:
    """首页用：按日期倒序取最近的文章，拆成头条 / 最新 / 更多。

    头条优先挑有配图的一篇；没有配图就退回第一篇。
    """
    conn = sqlite3.connect(str(DATABASE_FILE))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT article_id, title, date, summary, image, content FROM news "
            "WHERE date IS NOT NULL AND date <> '' "
            "ORDER BY date DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        conn.close()

    stories = [
        {
            "article_id": r["article_id"],
            "title": r["title"],
            "date": r["date"],
            "summary": r["summary"],
            "image": r["image"],
            "category": classify_news(r["title"], r["content"]),
        }
        for r in rows
    ]
    if not stories:
        return {"feature": None, "latest": [], "more": []}

    feature_index = next((i for i, s in enumerate(stories) if s["image"]), 0)
    feature = stories[feature_index]
    rest = [s for i, s in enumerate(stories) if i != feature_index]
    return {"feature": feature, "latest": rest[:5], "more": rest[5:9]}


def _search_context() -> Dict[str, Any]:
    """结果页/接口共用的一份上下文，避免两处逻辑各写一遍。"""
    started = time.perf_counter()

    query = _clean_query(request.args.get("q"))
    parsed = parse_query(query)
    modes = ALL_MODES + ("lsa",) if request.path == "/api/search" else ALL_MODES
    mode = _pick(request.args.get("mode"), modes, "hybrid")
    if request.path == "/search" and mode == "sbert" and not get_engine().stats()["sbert_enabled"]:
        mode = "hybrid"
    sort = _pick(request.args.get("sort"), ALL_SORTS, "relevance")
    date_from = _clean_date(request.args.get("date_from"))
    date_to = _clean_date(request.args.get("date_to"))
    date_from, date_to, date_conflict = merge_date_filters(
        date_from, date_to, parsed.date_from, parsed.date_to
    )
    page = _pick_int(request.args.get("page"), 1)

    browse = date_query(parsed)
    if browse:
        sort = "date"
    if date_conflict:
        rows = []
    else:
        rows = run_search(
            query if browse else parsed.keywords, mode=mode, sort=sort,
            date_from=date_from, date_to=date_to,
            exclude=parsed.excludes, prefer_recent=parsed.prefer_recent,
        )
    chunk, total, page, pages = paginate(rows, page)
    categories = categories_for_articles([row["article_id"] for row in chunk])
    images = images_for_articles([row["article_id"] for row in chunk])

    for row in chunk:
        row["snippet_html"] = highlight(row.get("snippet", ""), row.get("highlights", []))

    summaries = summaries_for_articles([row["article_id"] for row in chunk])

    suggestion = None
    if query and not browse and not date_conflict and (not total or not any(r["score_bm25"] for r in rows)):
        suggestion = suggest_query(query, get_engine().spelling_words())

    # Query terms that never occur in the corpus (helps tell "no such news"
    # apart from "results exist but do not answer the question").
    vocabulary = get_engine().vocabulary()
    missing_terms = [
        term for term in dict.fromkeys(tokenize(parsed.base))
        if term not in vocabulary
    ]

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

    return {
        "q": query,
        "mode": mode,
        "sort": sort,
        "date_from": date_from or "",
        "date_to": date_to or "",
        "date_conflict": date_conflict,
        "browse": browse,
        "query_weight": lexical_weight(parsed.base),
        "excluded": parsed.excludes,
        "suggestion": suggestion,
        "missing_terms": missing_terms,
        "items": chunk,
        "categories": categories,
        "images": images,
        "summaries": summaries,
        "total": total,
        "page": page,
        "pages": pages,
        "page_items": _page_items(page, pages),
        "elapsed_ms": elapsed_ms,
        "sort_labels": SORT_LABELS,
        "per_page": PER_PAGE,
    }


# ============================================================
# 四、路由
# ============================================================

@app.context_processor
def retrieval_display():
    info = get_engine().stats()
    enabled = info["sbert_enabled"]
    semantic = "Sentence-BERT" if enabled else ("LSA" if info["lsa_enabled"] else None)
    labels = MODE_LABELS.copy()
    if semantic:
        weights = info["hybrid_weights"]
        labels["hybrid"] = f"{weights[0]:.0%} BM25 + {weights[1]:.0%} {semantic}"
    else:
        labels["hybrid"] = "BM25 only"
    # Fixed reference run, only valid for the evaluated corpus and weights.
    benchmark = (enabled and info["hybrid_weights"] == [0.3, 0.7] and
                 info["corpus_sha256"] == "cc2c707d041f589c89f8857aea9145d241aadc2d1af0f0fb63ddd341b3f48970")
    return dict(retrieval=info, semantic_name=semantic, mode_labels=labels,
                show_benchmark=benchmark)


@app.route("/")
def index():
    """首页：新闻卡片（头条 / 最新 / 更多）+ 示例查询 + 语料概览。"""
    home = home_stories()
    return render_template(
        "index.html",
        active="home",
        stats=get_engine().stats(),
        feature=home["feature"],
        latest=home["latest"],
        more=home["more"],
        examples=(
            "clean energy", "international cooperation", "artificial intelligence",
            "scholarship", "research paper", "Guangzhou campus",
        ),
    )


@app.route("/search")
def search_page():
    """结果页：所有参数都走 query string，刷新/分享链接结果一致。"""
    return render_template("results.html", active="search", **_search_context())


@app.route("/api/search")
def api_search():
    """JSON 接口：给前端异步调用，也方便写测试和贴进报告附录。"""
    ctx = _search_context()
    categories = ctx["categories"]
    summaries = ctx["summaries"]
    items = []
    for row in ctx["items"]:
        items.append({
            "rank": row.get("rank"),
            "article_id": row.get("article_id"),
            "title": row.get("title"),
            "category": categories.get(row["article_id"]),
            "auto_summary": summaries.get(row["article_id"], ""),
            "date": row.get("date"),
            "url": row.get("url"),
            "summary": row.get("summary"),
            "snippet": row.get("snippet"),
            "highlights": row.get("highlights", []),
            "score": row.get("score"),
            "score_bm25": row.get("score_bm25"),
            "score_lsa": row.get("score_lsa"),
            "score_sbert": row.get("score_sbert"),
        })
    return jsonify(
        query=ctx["q"],
        suggestion=ctx["suggestion"],
        date_only=ctx["browse"],
        empty_reason=None if items else (
            "date_conflict" if ctx["date_conflict"] else
            "no_search_terms" if not ctx["browse"] and not tokenize(parse_query(ctx["q"]).base) else
            "no_match_in_range" if ctx["date_from"] or ctx["date_to"] else "no_match"),
        date_conflict=ctx["date_conflict"],
        mode=ctx["mode"],
        sort=ctx["sort"],
        total=ctx["total"],
        page=ctx["page"],
        pages=ctx["pages"],
        per_page=ctx["per_page"],
        elapsed_ms=ctx["elapsed_ms"],
        results=items,
    )


@app.route("/article/<article_id>")
def article_page(article_id: str):
    """详情页：展示清洗后的正文，体现 Task 2 的处理成果。"""
    row = fetch_article(article_id)
    if row is None:
        abort(404)

    paragraphs = [p.strip() for p in (row["content"] or "").split("\n") if p.strip()]
    summary = get_summary_cache().get(
        row["article_id"], content=row["content"], title=row["title"]
    )
    back_args = {k: v for k, v in request.args.items() if v}
    back_url = url_for("search_page", **back_args) if back_args else url_for("search_page")

    return render_template(
        "detail.html",
        active="search",
        row=row,
        category=classify_news(row["title"], row["content"]),
        auto_summary=summary,
        summary_sentences=len(split_sentences(summary)),
        paragraphs=paragraphs,
        back_url=back_url,
        q=back_args.get("q", ""),
        mode=back_args.get("mode") if back_args.get("mode") in ALL_MODES else None,
    )


@app.route("/api/summary/<article_id>")
def api_summary(article_id: str):
    """单篇自动摘要的 JSON 接口（News Summarization 拓展功能）。

    未知 article_id 返回 404，与 /article/<id> 保持一致，方便前端统一处理。
    """
    row = fetch_article(article_id)
    if row is None:
        return jsonify(error="article not found", article_id=article_id), 404

    summary = get_summary_cache().get(
        row["article_id"], content=row["content"], title=row["title"]
    )
    return jsonify(
        article_id=row["article_id"],
        title=row["title"],
        summary=summary,
        chars=len(summary),
        sentences=len(split_sentences(summary)),
        method="extractive TextRank",
    )


@app.route("/stats")
def stats_page():
    """统计页：语料规模、时间分布、检索模式说明。"""
    months = monthly_counts()
    peak = max((m["count"] for m in months), default=0) or 1
    for m in months:
        m["width"] = round(m["count"] / peak * 100, 1)

    category_counts = news_category_counts()
    return render_template(
        "stats.html",
        active="stats",
        stats=get_engine().stats(),
        months=months,
        categories=category_counts.most_common(),
        category_total=sum(category_counts.values()),
        per_page=PER_PAGE,
    )


@app.route("/healthz")
def healthz():
    """健康检查：用来确认索引建好了、语料条数对。"""
    try:
        info = get_engine().stats()
        return jsonify(ok=True, articles=info["articles"], lsa=info["lsa_enabled"],
                       sbert=info["sbert_enabled"], effective_modes=info["effective_modes"])
    except Exception as exc:                                  # noqa: BLE001
        return jsonify(ok=False, error=str(exc)), 500


# ============================================================
# 五、错误处理
# ============================================================

@app.errorhandler(404)
def handle_404(_error):
    return render_template("404.html", active=""), 404


@app.errorhandler(500)
def handle_500(error):
    app.logger.exception("未捕获的异常: %s", error)
    return render_template("404.html", active="", message="服务器内部错误，请回首页重试"), 500
