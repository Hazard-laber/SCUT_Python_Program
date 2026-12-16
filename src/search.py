"""Offline SCUT news retrieval: weighted BM25, TF-IDF/SVD LSA, and hybrid.

Compatible with the team's src.web.app contract. No network calls, model
downloads, database writes, or dependency installation happen in this module.
Run ``python src/search.py --help`` for the standalone interface.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date as Date
import hashlib
from functools import lru_cache
import html
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from urllib.parse import urlparse

# Optional dependencies are imported once, outside per-request indexing/search.
try:
    import numpy as np
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.preprocessing import normalize
    from threadpoolctl import threadpool_limits
    _LSA_IMPORT_ERROR = ""
except ImportError as exc:
    np = None
    _LSA_IMPORT_ERROR = f"Optional LSA dependency unavailable: {exc.name}"

ROOT = Path(__file__).resolve().parents[1]
DATABASE_FILE = Path(os.environ.get("SCUT_NEWS_DB", ROOT / "data/scut_news.db")).expanduser().resolve()
MODES = ("hybrid", "bm25", "lsa")
HYBRID_WEIGHTS = (0.7, 0.3)
TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?|[0-9]+(?:\.[0-9]+)?")
STOP_WORDS = frozenset("""
a an the and or but if then than as at by for from in into of on onto to with
without about above below between through during before after under over out
is are was were be been being am do does did doing has have had having it its
this that these those they their them he his him she her we our us you your i
me my mine who whom whose which what when where why how can could may might
must shall should will would not no nor so such both each any all some other
also very more most much many only own same just up down here there now
please find show tell give news scut latest recent related regarding articles
article information know want looking look get
""".split())
_LEMMA = {
    "children": "child", "people": "person", "men": "man", "women": "woman",
    "analyses": "analysis", "indices": "index", "studies": "study",
    "tumour": "tumor", "tumours": "tumor", "centre": "center", "centres": "center",
    "technologies": "technology", "universities": "university",
    "researches": "research", "uses": "use", "cases": "case",
}
_KEEP_S = frozenset("analysis basis crisis physics mathematics economics news gas campus virus focus species series process success business stress thesis status".split())


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "br", "div", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(value: object) -> str:
    """Normalize crawler text for indexing; never return generated HTML."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", html.unescape(value))
    text = text.replace("\\n", "\n").replace("\\r", "\n").replace("\\t", " ")
    text = re.sub(r"[\u200b-\u200f\ufeff\x00]", "", text)
    parser = _TextParser()
    parser.feed(text)
    parser.close()
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)


@lru_cache(maxsize=65536)
def _lemma(token: str) -> str:
    token = token.removesuffix("'s").removesuffix("'")
    if token in _LEMMA:
        return _LEMMA[token]
    if token in _KEEP_S:
        return token
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith(("ches", "shes", "xes", "zzes")):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Shared query/document normalization; conservative plural normalization."""
    text = unicodedata.normalize("NFKD", text.casefold().replace("’", "'"))
    if not text.isascii():
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return [_lemma(m.group()) for m in TOKEN_RE.finditer(text) if m.group() not in STOP_WORDS]


def _valid_date(value) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        Date.fromisoformat(value)
        return value
    except ValueError:
        return None


@dataclass(frozen=True)
class Article:
    article_id: str
    title: str
    date: str | None
    url: str
    content: str
    summary: str


@dataclass(frozen=True)
class SearchResult:
    rank: int
    article_id: str
    title: str
    date: str | None
    url: str
    summary: str
    snippet: str
    highlights: list[str]
    score: float
    score_bm25: float
    score_lsa: float

    def to_dict(self) -> dict:
        return asdict(self)


def load_articles(path: str | Path) -> tuple[list[Article], dict]:
    """Read a member-2 JSON file or the team's SQLite news table, read-only.

    Invalid individual records are counted and skipped. Invalid file structure,
    malformed JSON and incompatible database schemas fail explicitly.
    """
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"News data not found: {source}. Use --data data/news.json or prepare a database.")
    if source.suffix.lower() in {".json", ".jsonl"}:
        if source.suffix.lower() == ".jsonl":
            rows = [json.loads(line) for line in source.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        else:
            rows = json.loads(source.read_text(encoding="utf-8-sig"))
        if isinstance(rows, dict):
            rows = rows.get("articles")
        if not isinstance(rows, list):
            raise ValueError("News JSON must be an array, or an object with an articles array")
    else:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            columns = {r[1] for r in conn.execute("PRAGMA table_info(news)")}
            missing = {"article_id", "title", "date", "url", "content", "summary"} - columns
            if missing:
                raise ValueError(f"Incompatible news table; missing columns: {sorted(missing)}")
            rows = [dict(r) for r in conn.execute("SELECT * FROM news ORDER BY article_id")]
    docs, urls, ids = [], set(), set()
    report = {"input_records": len(rows), "skipped_records": 0, "duplicate_records": 0, "warnings": []}
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            report["skipped_records"] += 1
            report["warnings"].append(f"Record {position}: not an object")
            continue
        title = clean_text(row.get("title")).replace("\n", " ")
        content = clean_text(row.get("content"))
        url = row.get("url", "")
        url = url.strip() if isinstance(url, str) else ""
        try:
            parsed = urlparse(url)
            valid_url = parsed.scheme in {"http", "https"} and bool(parsed.netloc)
        except ValueError:
            valid_url = False
        if not title or not content or not valid_url:
            report["skipped_records"] += 1
            report["warnings"].append(f"Record {position}: empty title/content or invalid HTTP URL")
            continue
        if url in urls:
            report["duplicate_records"] += 1
            continue
        article_id = str(row.get("article_id") or row.get("id") or "").strip()
        if not article_id:
            match = re.search(r"c\d+a\d+", url)
            article_id = match.group() if match else hashlib.sha256(url.encode()).hexdigest()[:16]
        if article_id in ids:
            report["skipped_records"] += 1
            report["warnings"].append(f"Record {position}: article_id collision {article_id}")
            continue
        date = _valid_date(row.get("date"))
        if row.get("date") and date is None:
            report["warnings"].append(f"Record {position}: invalid date stored as null")
        summary = clean_text(row.get("summary")).replace("\n", " ") or content.split("\n")[0][:200]
        docs.append(Article(article_id, title, date, url, content, summary))
        urls.add(url)
        ids.add(article_id)
    # Stable corpus order, independent of JSON order or database rowid.
    docs.sort(key=lambda a: a.article_id)
    return docs, report


@dataclass
class _Snapshot:
    articles: list[Article]
    postings: dict[str, dict[int, int]]
    lengths: list[int]
    avg_length: float
    idf: dict[str, float]
    vectorizer: object
    svd: object
    vectors: object
    info: dict
    stamp: tuple


@dataclass
class _SmallCorpusSVD:
    """Exact thin SVD via XX^T, efficient when documents << vocabulary.

    XX^T = U S^2 U^T, and right singular vectors V = X^T U / S.
    Only positive singular values are retained to avoid division by zero.
    """
    components: object

    def transform(self, matrix):
        return matrix @ self.components


def _stamp(path: Path) -> tuple:
    # SQLite commits may touch only -wal while the main database stays unchanged.
    stat = path.stat()
    parts = [(stat.st_mtime_ns, stat.st_size)]
    if path.suffix.lower() not in {".json", ".jsonl"}:
        wal = Path(str(path) + "-wal")
        try:
            wal_stat = wal.stat()
            parts.append((wal_stat.st_mtime_ns, wal_stat.st_size))
        except FileNotFoundError:
            parts.append(None)
    return tuple(parts)


def _build(path: Path, enable_lsa: bool) -> _Snapshot:
    started = time.perf_counter()
    before = _stamp(path) if path.is_file() else None
    articles, report = load_articles(path)
    postings = defaultdict(dict)
    lengths, texts = [], []
    for i, doc in enumerate(articles):
        title, body = tokenize(doc.title), tokenize(doc.content)
        counts = Counter(body)
        # A title occurrence counts as three body occurrences in weighted BM25.
        counts.update({term: 3 * count for term, count in Counter(title).items()})
        lengths.append(len(body) + 3 * len(title))
        for term, count in counts.items():
            postings[term][i] = count
        # Reuse normalized tokens rather than tokenizing the entire corpus twice.
        texts.append(" ".join(title * 3 + body))
    n = len(articles)
    idf = {t: math.log1p((n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in postings.items()}
    vectorizer = svd = vectors = None
    reason = "Disabled explicitly" if not enable_lsa else _LSA_IMPORT_ERROR
    if enable_lsa and not reason:
        if n < 3 or len(postings) < 3:
            reason = "At least 3 documents and 3 terms are required for LSA"
        else:
            try:
                vectorizer = TfidfVectorizer(
                    tokenizer=str.split, token_pattern=None, lowercase=False,
                    ngram_range=(1, 2), sublinear_tf=True,
                )
                matrix = vectorizer.fit_transform(texts)
                dimensions = min(48, n - 1, matrix.shape[1] - 1)
                # Small corpora are faster and reproducible with one BLAS thread.
                with threadpool_limits(limits=1):
                    if n <= 500:
                        eigenvalues, eigenvectors = np.linalg.eigh((matrix @ matrix.T).toarray())
                        tolerance = max(matrix.shape) * np.finfo(float).eps * max(1.0, eigenvalues[-1])
                        order = np.argsort(eigenvalues)[::-1]
                        order = order[eigenvalues[order] > tolerance][:dimensions]
                        if not len(order):
                            raise ValueError("No nonzero latent dimensions")
                        components = matrix.T @ (eigenvectors[:, order] / np.sqrt(eigenvalues[order]))
                        svd = _SmallCorpusSVD(components)
                        vectors = normalize(svd.transform(matrix))
                    else:
                        svd = TruncatedSVD(n_components=dimensions, n_iter=7, random_state=42)
                        vectors = normalize(svd.fit_transform(matrix))
                if not np.isfinite(vectors).all():
                    raise ValueError("Non-finite LSA vectors")
                reason = ""
            except (ValueError, ArithmeticError) as exc:
                vectorizer = svd = vectors = None
                reason = f"LSA could not be built: {exc}"
    dates = [a.date for a in articles if a.date]
    canonical = json.dumps([asdict(a) for a in articles], ensure_ascii=False, sort_keys=True).encode()
    after = _stamp(path)
    if before != after:
        raise RuntimeError("News file changed during indexing; retry reload after writing has finished")
    info = {
        "articles": n, "date_min": min(dates, default=None), "date_max": max(dates, default=None),
        "lsa_enabled": vectors is not None, "lsa_reason": reason,
        "modes": list(MODES), "hybrid_weights": list(HYBRID_WEIGHTS),
        "effective_modes": {m: m if vectors is not None or m == "bm25" else "bm25" for m in MODES},
        "source": str(path), "source_format": "json" if path.suffix.lower() in {".json", ".jsonl"} else "sqlite",
        "corpus_sha256": hashlib.sha256(canonical).hexdigest(), "vocabulary": len(postings),
        "lsa_dimensions": int(vectors.shape[1]) if vectors is not None else 0,
        "lsa_solver": ("exact thin SVD via document Gram matrix" if isinstance(svd, _SmallCorpusSVD)
                       else "randomized truncated SVD") if vectors is not None else None,
        "build_ms": round((time.perf_counter() - started) * 1000, 3),
        "index_type": "in-memory inverted index", **report,
    }
    return _Snapshot(articles, dict(postings), lengths, sum(lengths) / max(1, n), idf,
                     vectorizer, svd, vectors, info, after)


def _snippet(doc: Article, terms: set[str]) -> tuple[str, list[str]]:
    text = re.sub(r"\s+", " ", doc.content)
    hits = [m for m in re.finditer(r"[A-Za-z]+(?:['’][A-Za-z]+)?|[0-9]+", text)
            if _lemma(m.group().casefold().replace("’", "'")) in terms]
    # Select the most informative 180-character window, rather than a lead-only excerpt.
    start = 0
    if hits:
        positions = [hit.start() for hit in hits]
        best = max(hits, key=lambda h: bisect_left(positions, h.start() + 145)
                   - bisect_left(positions, h.start() - 35))
        start = max(0, best.start() - 35)
        if start:
            boundary = text.find(" ", start, min(len(text), start + 25))
            if boundary != -1:
                start = boundary + 1
    end = min(len(text), start + 180)
    if end < len(text):
        boundary = text.rfind(" ", start, end)
        if boundary > start:
            end = boundary
    fragment = ("..." if start else "") + text[start:end] + ("..." if end < len(text) else "")
    # Original word forms are useful to the existing page's literal highlighter.
    surfaces = {m.group() for m in re.finditer(r"[A-Za-z]+(?:['’][A-Za-z]+)?|[0-9]+", doc.title + " " + fragment)
                if _lemma(m.group().casefold().replace("’", "'")) in terms}
    return fragment, sorted(surfaces, key=lambda word: (word.casefold(), word))


class SearchEngine:
    """Build once and reuse. reload() atomically publishes a new index snapshot."""
    def __init__(self, db_path: str | Path = DATABASE_FILE, *, enable_lsa: bool = True):
        self.source = Path(db_path).expanduser().resolve()
        self.enable_lsa = enable_lsa
        self._reload_lock = threading.Lock()
        self._snapshot = _build(self.source, self.enable_lsa)

    @classmethod
    def from_json(cls, path: str | Path, *, enable_lsa: bool = True) -> SearchEngine:
        return cls(path, enable_lsa=enable_lsa)

    def stats(self) -> dict:
        state = self._snapshot
        info = json.loads(json.dumps(state.info))
        try:
            info["source_changed"] = _stamp(self.source) != state.stamp
        except OSError:
            info["source_changed"] = True
        return info

    def reload(self) -> dict:
        # Failed rebuilds retain the complete previous index. Searches keep working.
        with self._reload_lock:
            new_state = _build(self.source, self.enable_lsa)
            self._snapshot = new_state
        return self.stats()

    def vocabulary(self) -> set[str]:
        """Indexed lemmas; used by the UI for typo suggestions."""
        return set(self._snapshot.postings)

    def search(self, query: str, top_k: int = 10, mode: str = "hybrid", *,
               date_from: str | None = None, date_to: str | None = None,
               exclude: list[str] | None = None) -> list[SearchResult]:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        if isinstance(top_k, bool) or not isinstance(top_k, int):
            raise TypeError("top_k must be an integer")
        for bound in (date_from, date_to):
            if bound is not None and _valid_date(bound) is None:
                raise ValueError("Date filters must be valid YYYY-MM-DD dates")
        if date_from and date_to and date_from > date_to:
            raise ValueError("date_from cannot be after date_to")
        state = self._snapshot
        terms = set(tokenize(query[:1000]))
        excluded_sets = []
        for phrase in (exclude or ()):
            phrase_terms = set(tokenize(str(phrase)))
            if phrase_terms:
                excluded_sets.append(phrase_terms)
        n = len(state.articles)
        if not terms or top_k <= 0 or not n:
            return []
        bm25 = [0.0] * n
        for term in sorted(terms):
            for i, tf in state.postings.get(term, {}).items():
                length_ratio = state.lengths[i] / max(1.0, state.avg_length)
                bm25[i] += state.idf[term] * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length_ratio))
        lsa = [0.0] * n
        active_lsa = state.vectors is not None and mode != "bm25"
        if active_lsa:
            vector = state.vectorizer.transform([" ".join(tokenize(query[:1000]))])
            if vector.nnz:
                projected = normalize(state.svd.transform(vector))
                lsa = np.clip(state.vectors @ projected[0], 0.0, 1.0).tolist()
        peak_bm25 = max(bm25, default=0.0)
        scored = []
        for i, doc in enumerate(state.articles):
            if excluded_sets and any(
                all(i in state.postings.get(term, {}) for term in group)
                for group in excluded_sets
            ):
                continue
            if (date_from and (not doc.date or doc.date < date_from)) or (date_to and (not doc.date or doc.date > date_to)):
                continue
            # A low positive SVD cosine is often projection noise; don't fill top-k with it.
            semantic = lsa[i] if lsa[i] >= 0.15 else 0.0
            if mode == "bm25" or not active_lsa:
                score = bm25[i]
            elif mode == "lsa":
                score = semantic
            else:
                lexical = bm25[i] / peak_bm25 if peak_bm25 else 0.0
                score = 0.7 * lexical + 0.3 * semantic
            if score > 1e-12:
                scored.append((score, i))
        # Dates and IDs only break exact relevance ties; no hidden recency boost.
        scored.sort(key=lambda item: state.articles[item[1]].article_id)
        scored.sort(key=lambda item: state.articles[item[1]].date or "", reverse=True)
        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for rank, (score, i) in enumerate(scored[:top_k], 1):
            doc = state.articles[i]
            snippet, highlights = _snippet(doc, terms)
            results.append(SearchResult(rank, doc.article_id, doc.title, doc.date, doc.url,
                                        doc.summary, snippet, highlights, float(score),
                                        float(bm25[i]), float(lsa[i])))
        return results


_engine: SearchEngine | None = None
_engine_lock = threading.Lock()


def get_engine() -> SearchEngine:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                _engine = SearchEngine()
    return _engine


def search(query: str, top_k: int = 10, mode: str = "hybrid") -> list[SearchResult]:
    return get_engine().search(query, top_k, mode)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--data", type=Path, default=DATABASE_FILE, help="member-2 JSON or team SQLite database")
    parser.add_argument("--mode", choices=MODES, default="hybrid")
    parser.add_argument("--top", "--top-k", type=int, default=5)
    parser.add_argument("--date-from")
    parser.add_argument("--date-to")
    parser.add_argument("--json", action="store_true", help="print JSON results")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--interactive", action="store_true", help="/quit, /stats and /reload commands")
    parser.add_argument("--no-lsa", action="store_true", help="run without optional ML dependencies")
    args = parser.parse_args(argv)
    if not args.query and not args.stats and not args.interactive:
        parser.error("provide a query, --stats or --interactive")
    try:
        engine = SearchEngine(args.data, enable_lsa=not args.no_lsa)
        if args.stats:
            print(json.dumps(engine.stats(), ensure_ascii=False, indent=2))
        if not engine.stats()["lsa_enabled"] and args.mode != "bm25":
            print(f"[BM25 fallback] {engine.stats()['lsa_reason']}", file=sys.stderr)

        def display(query):
            rows = engine.search(query, args.top, args.mode, date_from=args.date_from, date_to=args.date_to)
            if args.json:
                print(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2))
            elif not rows:
                print("No relevant articles found.")
            else:
                for r in rows:
                    print(f"{r.rank}. [{r.date or 'date unknown'}] {r.title}\n"
                          f"   score={r.score:.4f}  BM25={r.score_bm25:.4f}  LSA={r.score_lsa:.4f}\n"
                          f"   {r.snippet}\n   {r.url}\n")

        if args.query:
            display(args.query)
        if args.interactive:
            print("SCUT News Search | /quit /stats /reload")
            while True:
                try:
                    query = input("Query> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if query == "/quit":
                    break
                if query in {"/stats", "/reload"}:
                    print(json.dumps(engine.reload() if query == "/reload" else engine.stats(), indent=2))
                elif query:
                    display(query)
        return 0
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as exc:
        print(f"Search error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
