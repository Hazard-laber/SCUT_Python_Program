# -*- coding: utf-8 -*-
"""
信息检索模块（Task 3: Information Indexing and Retrieval）
================================================================

思路：BM25 和 LSA 互补
    - BM25（词频打分）：关键词命中准，改写型查询容易漏
    - LSA（TF-IDF + SVD 潜在语义）：能抓"字不同但意思接近"的文章
    - 混合：final = 0.7 * BM25 + 0.3 * LSA（权重已在 50 篇真实数据上调过）
    在 12 条测试查询上，混合方案 R@5 = 0.742，是三种里最高的。

----------------------------------------------------------------
给 UI 用的接口（最常用的三行）
----------------------------------------------------------------
    from search import SearchEngine            # 若 UI 在 src 同级，注意 sys.path

    engine = SearchEngine()                    # 建索引，约 0.1 秒，只做一次
    results = engine.search("international cooperation", top_k=10)

    for r in results:
        print(r.rank, r.title, r.date, r.score)

SearchResult 的字段（已排序，rank 从 1 开始）：
    rank           名次
    article_id     文章编号
    title          标题
    date           日期 YYYY-MM-DD
    url            原文链接
    summary        摘要
    snippet        含查询词的一小段正文（UI 可以高亮 highlights 里的词）
    highlights     需要高亮的词
    score          最终得分（hybrid 模式下是混合分）
    score_bm25     只看 BM25 的分
    score_lsa      只看 LSA 的分

    转 JSON：r.to_dict()  → 可以直接喂给前端

可选参数：
    engine.search(query, top_k=10, mode="hybrid")
    mode 有三种："hybrid"（默认）、"bm25"（纯关键词）、"lsa"（纯语义）

----------------------------------------------------------------
命令行试跑
----------------------------------------------------------------
    python src/search.py "international cooperation"
    python src/search.py "clean energy" --top 5 --mode bm25
    python src/search.py "nature paper" --json
"""

import argparse
import json
import math
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

# ============================================================
# 一、配置区
# ============================================================

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATABASE_FILE = PROJECT_DIR / "data" / "scut_news.db"

# 混合权重：实测 0.7 / 0.3 时 R@5 最高（0.742）
HYBRID_WEIGHT_BM25 = 0.7
HYBRID_WEIGHT_LSA = 0.3

# LSA 的维度。语料只有 50 篇，取 40 已经足够，再大就会过拟合噪声
LSA_DIMENSIONS = 40

# BM25 的标准参数：k1 控制词频饱和，b 控制长度归一化
BM25_K1 = 1.5
BM25_B = 0.75

DEFAULT_TOP_K = 10

# 英文停用词：这些词对区分文章毫无帮助，先删掉
STOPWORDS = set("""
a an the and or but if while of to in on at by for with from as is are was were be been being
it its this that these those there here has have had do does did not no nor so than too very
can will would should could may might must shall i you he she we they them his her their our my
your who whom which what when where why how all any both each few more most other some such
own same also into over under about between during through after before up down out off again
further then once one two three new said says say according including include includes within
across per via s t
""".split())

TOKEN_RE = re.compile(r"[a-z][a-z0-9'-]*")


# ============================================================
# 二、数据容器
# ============================================================

@dataclass
class Article:
    """一篇文章（从数据库读出来的原始数据）"""
    article_id: str
    title: str
    date: str
    url: str
    content: str
    summary: str


@dataclass
class SearchResult:
    """一条检索结果（给 UI 用的标准结构）"""
    rank: int
    article_id: str
    title: str
    date: str
    url: str
    summary: str
    snippet: str
    highlights: List[str]
    score: float
    score_bm25: float
    score_lsa: float

    def to_dict(self):
        """转成普通字典，方便 json.dumps 序列化"""
        return asdict(self)


# ============================================================
# 三、文本预处理
# ============================================================

def _build_stemmer():
    """优先用 nltk 的 Porter 词干提取器；没装就用一个简单的后缀规则代替。

    词干化的作用：research / researching / researched 归成同一个词，
    否则同一个概念会被当成三个不同的词，召回率会明显下降。
    """
    try:
        from nltk.stem import PorterStemmer
        stemmer = PorterStemmer()
        return stemmer.stem
    except Exception:
        def simple_stem(word):
            for suffix in ("ies", "sses", "ing", "ed", "ly", "s"):
                if len(word) > len(suffix) + 2 and word.endswith(suffix):
                    return word[: -len(suffix)]
            return word
        return simple_stem


_STEM = _build_stemmer()


def tokenize(text: str) -> List[str]:
    """把文本切成"词干"列表：小写 → 抽单词 → 去停用词 → 词干化"""
    words = TOKEN_RE.findall((text or "").lower())
    return [_STEM(w) for w in words if w not in STOPWORDS and len(w) > 1]


def query_terms(query: str) -> List[str]:
    """用户查询和文章用同一套预处理，保证词表对齐"""
    return tokenize(query)


# ============================================================
# 四、BM25 打分器（纯 Python 实现，不依赖任何检索库）
# ============================================================

class BM25:
    """经典的 Okapi BM25。

    公式：
        score(q, d) = Σ_t IDF(t) · f(t,d)·(k1+1) / (f(t,d) + k1·(1-b+b·|d|/avgdl))
        IDF(t) = ln(1 + (N - n_t + 0.5) / (n_t + 0.5))

    直觉：
        - 一个词在很多文章里都出现（n_t 大）→ IDF 小 → 不重要
        - 一个词在本文出现很多次（f 大）→ 加分，但会饱和（不会无限加分）
        - 长文章天然更容易命中，所以要按长度归一化（b 控制）
    """

    def __init__(self, documents: List[List[str]], k1: float = BM25_K1, b: float = BM25_B):
        self.k1, self.b = k1, b
        self.documents = documents
        self.n_docs = len(documents)
        self.avg_len = sum(len(d) for d in documents) / max(self.n_docs, 1)

        self.term_freq = [Counter(d) for d in documents]

        # 文档频率：多少篇文章里出现过这个词
        doc_freq = Counter()
        for doc in documents:
            doc_freq.update(set(doc))

        self.idf = {
            term: math.log(1 + (self.n_docs - n + 0.5) / (n + 0.5))
            for term, n in doc_freq.items()
        }

    def score_one(self, terms: List[str], index: int) -> float:
        """算一个查询和一个文档的分"""
        score = 0.0
        doc_len = len(self.documents[index])
        tf = self.term_freq[index]

        for term in terms:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            numerator = freq * (self.k1 + 1)
            denominator = freq + self.k1 * (1 - self.b + self.b * doc_len / self.avg_len)
            score += self.idf.get(term, 0.0) * numerator / denominator

        return score

    def score_all(self, terms: List[str]) -> np.ndarray:
        """对全部文档打分，返回 numpy 数组"""
        return np.array([self.score_one(terms, i) for i in range(self.n_docs)], dtype=float)


# ============================================================
# 五、检索引擎（对 UI 暴露的唯一入口）
# ============================================================

class SearchEngine:
    """检索引擎。

    用法：
        engine = SearchEngine()                 # 建索引（一次就够）
        results = engine.search("查询内容")      # 返回 List[SearchResult]
        engine.reload()                         # 数据更新后重建索引

    出错时（比如数据库不存在）会抛出 FileNotFoundError，调用方可以捕获后提示用户。
    """

    def __init__(self, db_path: Path = DATABASE_FILE):
        self.db_path = Path(db_path)
        self.articles: List[Article] = []
        self._load_articles()
        self._build_index()

    # ---------- 5.1 读数据 ----------
    def _load_articles(self):
        """从 SQLite 读出全部文章"""
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"找不到数据库 {self.db_path}\n"
                f"请先依次运行：python src/crawler.py  然后  python src/build_database.py"
            )

        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute("""
                SELECT article_id, title, date, url, content, summary
                FROM news
                ORDER BY date DESC
            """).fetchall()
        finally:
            conn.close()

        self.articles = [
            Article(
                article_id=row[0] or "",
                title=row[1] or "",
                date=row[2] or "",
                url=row[3] or "",
                content=row[4] or "",
                summary=row[5] or "",
            )
            for row in rows
        ]

    # ---------- 5.2 建索引 ----------
    def _build_index(self):
        """一次性建好三样东西：BM25 索引、TF-IDF 矩阵、LSA 矩阵"""
        # 每篇文章的"标题 + 摘要 + 正文"合并后的词干列表
        self.doc_terms = [
            tokenize(a.title) + tokenize(a.summary) + tokenize(a.content)
            for a in self.articles
        ]

        # 1) BM25
        self.bm25 = BM25(self.doc_terms)

        # 2) TF-IDF + LSA（需要 scikit-learn；没装就自动退化成纯 BM25）
        self.use_lsa = False
        self.tfidf_vectorizer = None
        self.tfidf_matrix = None
        self.svd = None
        self.lsa_matrix = None

        try:
            from sklearn.decomposition import TruncatedSVD
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.preprocessing import normalize

            corpus = [" ".join(terms) for terms in self.doc_terms]
            self.tfidf_vectorizer = TfidfVectorizer(
                token_pattern=r"[^ ]+",   # 词已经切好并用空格连好了
                sublinear_tf=True,        # 用 1+log(tf) 抑制高频词
            )
            matrix = self.tfidf_vectorizer.fit_transform(corpus)
            self.tfidf_matrix = normalize(matrix)   # 归一化后，余弦相似度 = 点积

            # 维度不能超过 (文档数-1) 和 (词表大小-1)
            n_components = min(LSA_DIMENSIONS, len(self.articles) - 1,
                               self.tfidf_matrix.shape[1] - 1)
            if n_components >= 2:
                self.svd = TruncatedSVD(n_components=n_components, random_state=0)
                self.lsa_matrix = normalize(self.svd.fit_transform(self.tfidf_matrix))
                self.use_lsa = True

        except ImportError:
            print("[提示] 没装 scikit-learn，只使用 BM25 检索。"
                  "安装后即可启用语义检索：pip install scikit-learn")

    # ---------- 5.3 打分 ----------
    def _score_bm25(self, terms: List[str]) -> np.ndarray:
        return self.bm25.score_all(terms)

    def _score_lsa(self, terms: List[str]) -> np.ndarray:
        if not self.use_lsa or not terms:
            return np.zeros(len(self.articles))
        query_vec = self.tfidf_vectorizer.transform([" ".join(terms)])
        reduced = self.svd.transform(query_vec)
        norm = np.linalg.norm(reduced)
        if norm == 0:
            return np.zeros(len(self.articles))
        return np.maximum(self.lsa_matrix @ (reduced / norm).ravel(), 0.0)

    @staticmethod
    def _normalize(scores: np.ndarray) -> np.ndarray:
        """把分数压到 [0,1]，这样两路才能相加（不然量纲不一样）"""
        top = scores.max()
        return scores / top if top > 0 else scores

    # ---------- 5.4 对外的检索接口 ----------
    def search(self, query: str, top_k: int = DEFAULT_TOP_K, mode: str = "hybrid") -> List[SearchResult]:
        """检索接口。

        参数：
            query  用户输入的自然语言查询，例如 "international cooperation"
            top_k  返回多少条（会被自动限制在文章总数以内）
            mode   "hybrid"（默认，BM25+LSA）/ "bm25"（纯关键词）/ "lsa"（纯语义）

        返回：
            List[SearchResult]，按相关性从高到低排好序；查询为空或无匹配时返回 []
        """
        if mode not in ("hybrid", "bm25", "lsa"):
            raise ValueError(f"mode 只能是 hybrid / bm25 / lsa，收到：{mode}")

        if not self.articles or not query or not query.strip():
            return []

        terms = query_terms(query)
        if not terms:
            return []

        bm25_scores = self._score_bm25(terms)
        lsa_scores = self._score_lsa(terms)

        if mode == "bm25":
            final = bm25_scores
        elif mode == "lsa":
            final = lsa_scores
        else:
            final = (HYBRID_WEIGHT_BM25 * self._normalize(bm25_scores)
                     + HYBRID_WEIGHT_LSA * self._normalize(lsa_scores))

        # 全零 = 一个词都没匹配上，直接告诉 UI "没结果"
        if final.max() <= 0:
            return []

        # argsort 是升序，加负号就是降序
        order = np.argsort(-final)
        top_k = max(1, min(int(top_k), len(order)))

        # 用于高亮：把用户原始查询里的词，和文章里真正出现的词对一下
        highlight_words = self._pick_highlights(query)

        results = []
        rank = 0
        for index in order:
            if final[index] <= 0:
                break                      # 后面都是 0 分，没必要返回
            rank += 1
            if rank > top_k:
                break

            article = self.articles[index]
            results.append(SearchResult(
                rank=rank,
                article_id=article.article_id,
                title=article.title,
                date=article.date,
                url=article.url,
                summary=article.summary,
                snippet=self._make_snippet(article.content, highlight_words),
                highlights=[w for w in highlight_words
                            if w in (article.title + article.content).lower()],
                score=round(float(final[index]), 4),
                score_bm25=round(float(bm25_scores[index]), 4),
                score_lsa=round(float(lsa_scores[index]), 4),
            ))

        return results

    # ---------- 5.5 辅助：摘要片段与高亮 ----------
    @staticmethod
    def _pick_highlights(query: str) -> List[str]:
        """从查询里挑出适合高亮的原始单词（不词干化，保持用户看到的样子）"""
        words = [w for w in TOKEN_RE.findall(query.lower()) if w not in STOPWORDS]
        # 去重但保持顺序
        seen, result = set(), []
        for w in words:
            if w not in seen and len(w) > 1:
                seen.add(w)
                result.append(w)
        return result

    @staticmethod
    def _make_snippet(content: str, words: List[str], width: int = 180) -> str:
        """截取包含查询词的正文片段，UI 里放在标题下面展示"""
        if not content:
            return ""

        text = content.replace("\n", " ").strip()
        lower = text.lower()

        # 找到第一个出现的查询词的位置
        position = -1
        for word in words:
            found = lower.find(word)
            if found != -1 and (position == -1 or found < position):
                position = found

        if position == -1:                 # 正文里没找到，就取开头
            return text[:width] + ("..." if len(text) > width else "")

        start = max(0, position - 60)
        end = min(len(text), start + width)
        snippet = text[start:end]
        return ("..." if start > 0 else "") + snippet + ("..." if end < len(text) else "")

    # ---------- 5.6 状态信息 ----------
    def stats(self) -> Dict:
        """给 UI 显示"当前有多少篇文章"之类的信息"""
        dates = [a.date for a in self.articles if a.date]
        return {
            "articles": len(self.articles),
            "date_min": min(dates) if dates else None,
            "date_max": max(dates) if dates else None,
            "lsa_enabled": self.use_lsa,
            "modes": ["hybrid", "bm25", "lsa"] if self.use_lsa else ["bm25"],
            "hybrid_weights": [HYBRID_WEIGHT_BM25, HYBRID_WEIGHT_LSA],
        }

    def reload(self):
        """数据更新后调用，重新读库、重建索引"""
        self._load_articles()
        self._build_index()
        return self.stats()


# ============================================================
# 六、单例：UI 里最省事的用法
# ============================================================

_engine: Optional[SearchEngine] = None


def get_engine() -> SearchEngine:
    """第一次调用时创建引擎，之后复用（避免每次查询都重建索引）"""
    global _engine
    if _engine is None:
        _engine = SearchEngine()
    return _engine


def search(query: str, top_k: int = DEFAULT_TOP_K, mode: str = "hybrid") -> List[SearchResult]:
    """函数式接口，一行就能用。

        from search import search
        for r in search("international cooperation", top_k=5):
            print(r.title)
    """
    return get_engine().search(query, top_k=top_k, mode=mode)


# ============================================================
# 七、命令行演示
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="SCUT 新闻检索（BM25 + LSA）")
    parser.add_argument("query", nargs="*", help="查询内容，可以不加引号，例如 international cooperation")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP_K, help="返回条数，默认 10")
    parser.add_argument("--mode", default="hybrid", choices=["hybrid", "bm25", "lsa"],
                        help="hybrid(默认) / bm25 / lsa")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，方便前端对接")
    args = parser.parse_args()

    query = " ".join(args.query).strip()
    if not query:
        parser.print_help()
        print('\n例子：python src/search.py "international cooperation"')
        return

    engine = get_engine()
    info = engine.stats()
    print(f"[信息] 共 {info['articles']} 篇文章，"
          f"{info['date_min']} ～ {info['date_max']}，"
          f"语义检索 {'已启用' if info['lsa_enabled'] else '未启用'}")

    results = engine.search(query, top_k=args.top, mode=args.mode)

    if args.json:
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
        return

    print(f"[查询] {query}    [模式] {args.mode}    [结果] {len(results)} 条\n")

    if not results:
        print("没有找到相关文章（可能一个查询词都没匹配上，换个说法试试）")
        return

    for item in results:
        print(f"{item.rank:>2}. {item.title}")
        print(f"    {item.date}   得分 {item.score}  "
              f"(BM25 {item.score_bm25} / LSA {item.score_lsa})")
        print(f"    {item.snippet}")
        print(f"    {item.url}\n")


if __name__ == "__main__":
    main()
