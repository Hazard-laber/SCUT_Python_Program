# -*- coding: utf-8 -*-
"""News Summarization: extractive summaries for the SCUT English news corpus.

Pipeline
--------
1. ``split_sentences``  — paragraph-aware sentence segmentation that survives
   abbreviations ("Dr.", "U.S."), initials ("J. Smith") and decimals ("3.5").
2. ``tokenize``         — lowercase content words, stop words removed.
3. ``build_similarity_matrix`` — pairwise sentence overlap similarity.
4. ``rank_sentences``   — TextRank (PageRank over the sentence graph).
5. ``sentence_weights`` — news-specific re-weighting (lead position, title
   overlap, weak openings, length, boilerplate).
6. ``summarize_text``   — pick the best sentences inside a *soft* length
   window and put them back in the original order.

The module is intentionally pure standard library: the web layer must be able
to import it without installing anything, and the demo has to work offline.

Public API (stable, used by ``src/web/app.py``)::

    from src.summarize import split_sentences, summarize_text
    from src.summarize import get_summary_cache, summary_for

CLI::

    python src/summarize.py                 # compare first 5 articles
    python src/summarize.py --top 10
    python src/summarize.py --all           # corpus statistics
    python src/summarize.py --text "..."    # summarise ad-hoc text
    python src/summarize.py --article c640a61055
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Sequence

# ============================================================
# 一、可调参数（全部集中在这里，改完立即生效）
# ============================================================

DAMPING = 0.85                 # TextRank damping factor
TOLERANCE = 1e-4               # stop iterating when scores move less than this
MAX_ITER = 100

LEAD_BOOST = 0.35              # front-of-article bonus (inverted pyramid)
WEAK_START_PENALTY = 0.65      # sentences starting with "He / This / However"
TITLE_BOOST = 0.30             # reward sentences sharing words with the title
LENGTH_PENALTY_BASE = 320      # longer sentences get discounted
FACT_BONUS = 0.08              # sentences carrying a year/number/percentage
BOILERPLATE_PENALTY = 0.35     # "click here", "photo by", "all rights reserved"
BACKGROUND_PENALTY = 0.80      # "Founded in ...", "is one of the ..." context

MIN_SENTENCES = 2              # never return fewer whole sentences than this
MAX_SENTENCES = 5              # never return more than this
TARGET_CHARS = 230             # aim to stop adding sentences around here
HARD_MAX_CHARS = 340           # soft ceiling; only used to reject candidates
MIN_SENTENCE_CHARS = 30        # shorter units are usually captions/fragments
DEDUPE_THRESHOLD = 0.75        # Jaccard above this = same content, keep one
ABSOLUTE_MAX_CHARS = 480       # pathological single-sentence fallback

WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\u2019-]*|\d+(?:[.,]\d+)*")
SENTENCE_END_RE = re.compile(r"[.!?][\"')\]\u201d\u2019]*$")
BOUNDARY_RE = re.compile(r"(?<=[.!?])[\"')\]\u201d\u2019]*\s+")
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+(?:\.\d+)?\s?%|\b\d{3,}\b")

# Abbreviations whose trailing dot does not end a sentence.
ABBREVIATIONS = frozenset("""
dr drs prof mr mrs ms messrs inc ltd co corp corp's vs etc al fig figs no nos
vol vols pp ed eds st mt ft gen sen rep gov dept univ assoc ave blvd rd jr sr
ph.d u.s u.s.a u.k u.n e.g i.e a.m p.m jan feb mar apr jun jul aug sep sept
oct nov dec approx ca cf resp
""".split())

# Words that make a sentence a poor standalone summary opener: the reader has
# no idea what "He" or "This" refers to once the sentence is lifted out of the
# article.
WEAK_STARTS = (
    "he ", "she ", "it ", "its ", "they ", "their ", "them ", "this ", "these ",
    "those ", "that ", "such ", "however,", "however ", "moreover,",
    "furthermore,", "therefore,", "thus,", "also,", "meanwhile,", "besides,",
    "in addition,", "as a result,", "but ", "and ", "the team ", "the group ",
)

BOILERPLATE_MARKERS = (
    "click here", "for more information", "all rights reserved", "photo by",
    "photo:", "editor:", "copyright", "read more", "scan the qr",
    "follow us", "subscribe", "previous article", "next article",
)

# Captions and figure notes are body text in the crawled HTML but are not part
# of the story, so they must never become the summary's opening sentence.
CAPTION_PREFIXES = (
    "figure", "fig.", "fig ", "table", "photo", "image", "chart", "source:",
)

# Sentences that describe the organisation rather than the news. They are
# useful context but rarely the point of the article, so they get demoted.
BACKGROUND_MARKERS = (
    "is one of the", "is among the", "has been committed", "was founded",
    "founded in", "established in", "located in", "organized by",
    "sponsored by", "co-hosted by", "consists of", "is a national",
    "is a comprehensive", "ranked among",
)

STOP_WORDS = frozenset("""
a an the and or but if then than as at by for from in into of on onto to with
without about above below between through during before after under over out
up down off again further once here there when where why how all any both each
few more most other some such no nor not only own same so too very can will
just should now is are was were be been being am do does did doing have has
had having it its this that these those i me my we our us you your he him his
she her they them their who whom whose which what also however therefore thus
said says say according new one two three first second third scut university
""".split())

ROOT = Path(__file__).resolve().parents[1]
DATABASE_FILE = Path(
    os.environ.get("SCUT_NEWS_DB", ROOT / "data" / "scut_news.db")
).expanduser().resolve()


# ============================================================
# 二、切句
# ============================================================

def _last_token(text: str) -> str:
    """Return the last whitespace-delimited token, punctuation stripped."""
    tokens = text.rsplit(" ", 1)
    return tokens[-1] if tokens else ""


def _ends_with_abbreviation(piece: str) -> bool:
    """True when the piece ends with a dot that does not close a sentence."""
    tail = _last_token(piece).rstrip("\"')]\u201d\u2019")
    if not tail.endswith("."):
        return False
    bare = tail.strip(".").lower()
    if not bare:
        return False
    if bare in ABBREVIATIONS:
        return True
    if len(bare) == 1 and bare.isalpha():        # "J. Smith"
        return True
    if "." in bare:                              # "U.S." / "e.g."
        return True
    return False


def _starts_weak(next_piece: str) -> bool:
    """True when the next piece clearly continues the previous sentence.

    A lowercase opener after a full stop almost always means the "stop" was an
    abbreviation dot or a quoted fragment, not a real sentence break.
    """
    head = next_piece.lstrip("\"'([\u201c\u2018 ")
    return bool(head) and head[0].islower()


def split_sentences(text: Optional[str]) -> List[str]:
    """Split article text into sentences, keeping them in reading order.

    Args:
        text: Cleaned article body. Paragraph breaks (``\\n``) are treated as
            soft boundaries, so a paragraph without a final dot still closes.

    Returns:
        A list of non-empty sentences. Punctuation is preserved so the
        extracted summary reads like the original text.
    """
    if not text:
        return []

    blocks = [b.strip() for b in text.split("\n") if b.strip()]
    numbered: List[tuple[int, str]] = []

    for block_index, block in enumerate(blocks):
        cleaned = re.sub(r"\s+", " ", block).strip()
        # The crawler's HTML cleaning sometimes glues "biology.Relevant"
        # together; restore the missing space so the splitter can see the end.
        # Two lowercase letters are required so "U.S." and "Dr." stay intact.
        cleaned = re.sub(r"(?<=[a-z]{2}[.!?])(?=[A-Z\"\u201c])", " ", cleaned)
        if not cleaned:
            continue
        start = 0
        for match in BOUNDARY_RE.finditer(cleaned):
            cut = match.end()
            numbered.append((block_index, cleaned[start:cut].strip()))
            start = cut
        if start < len(cleaned):
            numbered.append((block_index, cleaned[start:].strip()))

    # Merge the pieces that were cut in the wrong place. A paragraph break is a
    # hard boundary in this corpus, so merging never crosses blocks.
    sentences: List[str] = []
    previous_block = -1
    for block_index, piece in numbered:
        if not piece:
            continue
        same_block = block_index == previous_block and sentences
        if same_block and (sentences[-1] and (
            _ends_with_abbreviation(sentences[-1]) or _starts_weak(piece)
        )):
            sentences[-1] = f"{sentences[-1]} {piece}"
        else:
            sentences.append(piece)
            previous_block = block_index
    return sentences


# ============================================================
# 三、分词与相似度
# ============================================================

def tokenize(sentence: str) -> List[str]:
    """Lowercase content words of one sentence, without stop words.

    Args:
        sentence: Raw sentence text.

    Returns:
        Word list used for similarity and overlap checks. Order is kept so the
        result is easy to debug, but only the set matters downstream.
    """
    words = []
    for raw in WORD_RE.findall(sentence or ""):
        word = raw.lower().replace("\u2019", "'")
        if word.endswith("'s"):
            word = word[:-2]
        word = word.strip("'-")
        if len(word) < 2 or word in STOP_WORDS:
            continue
        words.append(word)
    return words


def sentence_similarity(tokens_a: Sequence[str], tokens_b: Sequence[str]) -> float:
    """Overlap similarity, length-normalised with logs.

    Args:
        tokens_a: Content words of the first sentence.
        tokens_b: Content words of the second sentence.

    Returns:
        A value in ``[0, 1]``-ish range; larger means "about the same thing".
        Dividing by ``log(len)`` stops long sentences from winning just
        because they share more words by chance.
    """
    set_a, set_b = set(tokens_a), set(tokens_b)
    if not set_a or not set_b:
        return 0.0
    common = len(set_a & set_b)
    if not common:
        return 0.0
    denominator = math.log(len(set_a) + 1) + math.log(len(set_b) + 1)
    return common / denominator if denominator else 0.0


def build_similarity_matrix(sentences: Sequence[str]) -> List[List[float]]:
    """Build the symmetric N x N sentence similarity matrix.

    Args:
        sentences: Sentences in reading order.

    Returns:
        ``matrix[i][j]`` = similarity between sentence ``i`` and ``j``.
        Diagonal is zero so a sentence never votes for itself.
    """
    token_lists = [tokenize(s) for s in sentences]
    size = len(sentences)
    matrix = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1, size):
            score = sentence_similarity(token_lists[i], token_lists[j])
            matrix[i][j] = score
            matrix[j][i] = score
    return matrix


# ============================================================
# 四、TextRank
# ============================================================

def rank_sentences(matrix: Sequence[Sequence[float]]) -> List[float]:
    """Score sentences with TextRank (PageRank on the similarity graph).

    Args:
        matrix: Symmetric similarity matrix from ``build_similarity_matrix``.

    Returns:
        One score per sentence. Scores sum to ~1.0.
    """
    size = len(matrix)
    if size == 0:
        return []
    if size == 1:
        return [1.0]

    # How much voting power each sentence has in total.
    out_weight = [sum(row) or 1.0 for row in matrix]
    scores = [1.0 / size] * size

    for _ in range(MAX_ITER):
        updated = []
        for i in range(size):
            total = 0.0
            for j in range(size):
                if matrix[j][i]:
                    total += matrix[j][i] / out_weight[j] * scores[j]
            updated.append((1.0 - DAMPING) / size + DAMPING * total)
        change = sum(abs(a - b) for a, b in zip(updated, scores))
        scores = updated
        if change < TOLERANCE:
            break
    return scores


# ============================================================
# 五、新闻专用修正 + 选句
# ============================================================

def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def sentence_weights(
    sentences: Sequence[str],
    title: Optional[str] = None,
) -> List[float]:
    """Turn raw TextRank scores into news-aware weights.

    Corrections on top of pure TextRank, all of them news-writing common sense
    rather than tuned magic:

    * lead boost — the first paragraph carries who/when/what;
    * weak-start penalty — a lifted-out "He also said" is unreadable alone;
    * length penalty — long sentences eat the character budget;
    * title overlap — keep sentences on the headline's topic;
    * fact bonus, boilerplate/background/caption demotion.

    Args:
        sentences: Sentences in reading order.
        title: Optional headline, used to reward on-topic sentences.

    Returns:
        Weight per sentence, same order as ``sentences``.
    """
    if not sentences:
        return []

    base = rank_sentences(build_similarity_matrix(sentences))
    title_tokens = set(tokenize(title or ""))
    size = len(sentences)
    weights: List[float] = []

    for index, sentence in enumerate(sentences):
        weight = base[index]

        # Position: index 0 gets the full boost, the last sentence none.
        position = 1.0 - index / max(1, size - 1)
        weight *= 1.0 + LEAD_BOOST * position

        lowered = sentence.lower().lstrip()
        if lowered.startswith(WEAK_STARTS):
            weight *= WEAK_START_PENALTY
        if any(marker in lowered for marker in BOILERPLATE_MARKERS):
            weight *= BOILERPLATE_PENALTY
        if lowered.startswith(CAPTION_PREFIXES):
            weight *= 0.25
        if any(marker in lowered for marker in BACKGROUND_MARKERS):
            weight *= BACKGROUND_PENALTY

        if title_tokens:
            overlap = len(set(tokenize(sentence)) & title_tokens)
            weight *= 1.0 + TITLE_BOOST * overlap / len(title_tokens)

        if YEAR_RE.search(sentence):
            weight *= 1.0 + FACT_BONUS

        weight /= 1.0 + len(sentence) / LENGTH_PENALTY_BASE
        weights.append(weight)

    return weights


def _pick_sentences(
    sentences: Sequence[str],
    weights: Sequence[float],
    max_sentences: int,
    max_chars: int,
) -> List[int]:
    """Choose sentence indices by weight inside a soft character budget.

    The budget is soft on purpose: a summary that stops mid-sentence is worse
    than one that is 40 characters too long, so a sentence is never cut here.
    """
    order = sorted(range(len(sentences)), key=lambda i: weights[i], reverse=True)
    token_sets = [set(tokenize(s)) for s in sentences]
    chosen: List[int] = []
    total = 0

    # Lead preference: in news writing the first sentence normally answers
    # who / when / what, so it is kept unless it is boilerplate, unreadable on
    # its own, or so long it would eat the whole budget. Without this prior a
    # long detail sentence can crowd out the actual headline.
    lead_ok = (
        len(sentences) > 1
        and MIN_SENTENCE_CHARS <= len(sentences[0]) <= ABSOLUTE_MAX_CHARS
        and not sentences[0].lower().lstrip().startswith(WEAK_STARTS)
        and not sentences[0].lower().lstrip().startswith(CAPTION_PREFIXES)
        and not any(m in sentences[0].lower() for m in BOILERPLATE_MARKERS)
    )
    if lead_ok:
        chosen.append(0)
        total = len(sentences[0])

    if not chosen:
        # Highest-scoring sentence that still leaves room for a second one.
        fitting = [i for i in order if len(sentences[i]) <= max_chars * 0.8]
        chosen.append(fitting[0] if fitting else order[0])
        total = len(sentences[chosen[0]])

    for index in order:
        if index in chosen:
            continue
        if len(chosen) >= max_sentences:
            break
        # Near-duplicate of something already chosen: skip.
        if any(_jaccard(token_sets[index], token_sets[other]) >= DEDUPE_THRESHOLD
               for other in chosen):
            continue
        # Captions never join a summary that already has real content.
        if chosen and sentences[index].lower().lstrip().startswith(CAPTION_PREFIXES):
            continue
        # Fragments ("Photo: X") only fill in if nothing better exists.
        if len(chosen) >= MIN_SENTENCES and len(sentences[index]) < MIN_SENTENCE_CHARS:
            continue
        # Over the ceiling: keep scanning for a shorter candidate instead of
        # accepting the overlong sentence just because it scores high.
        if total + len(sentences[index]) > max_chars:
            continue
        chosen.append(index)
        total += len(sentences[index])
        if len(chosen) >= MIN_SENTENCES and total >= TARGET_CHARS:
            break

    # Budget rejected everything: fall back to whole sentences, never cut text.
    # A single sentence is enough when it already fills the target length.
    if len(chosen) < min(MIN_SENTENCES, len(order)) and total < TARGET_CHARS:
        for index in order:
            if index not in chosen:
                chosen.append(index)
            if len(chosen) >= MIN_SENTENCES:
                break
    return sorted(chosen)


def _clip_to_words(text: str, limit: int) -> str:
    """Emergency clip at a word boundary — only for pathological sentences."""
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{cut}…"


# The crawler keeps typographic characters from the source HTML. A few of them
# (notably U+2011, the non-breaking hyphen in "high‑energy") have no glyph in
# the default Windows font stack, so the browser paints a tofu box instead of a
# dash. Map them to plain ASCII here, at the very last step, so the stored
# article text stays untouched.
_GLYPH_FIXES = (
    ("\u2011", "-"),   # non-breaking hyphen  high‑energy -> high-energy
    ("\u2010", "-"),   # hyphen
    ("\u2009", " "),   # thin space
    ("\u202f", " "),   # narrow no-break space
    ("\u00a0", " "),   # no-break space
    ("\u200b", ""),    # zero-width space
    ("\ufeff", ""),    # byte order mark that leaked into the text
)


def _normalize_glyphs(text: str) -> str:
    """Replace characters that render as boxes in common browser fonts."""
    for bad, good in _GLYPH_FIXES:
        if bad in text:
            text = text.replace(bad, good)
    return text


def _render(sentences: Sequence[str], chosen: Sequence[int]) -> str:
    """Join chosen sentence indices in reading order into one paragraph."""
    parts: List[str] = []
    for index in chosen:
        sentence = sentences[index].strip()
        if not SENTENCE_END_RE.search(sentence):
            sentence = f"{sentence}."
        parts.append(sentence)
    return _normalize_glyphs(" ".join(parts))


def summarize_text(
    text: Optional[str],
    title: Optional[str] = None,
    max_sentences: int = MAX_SENTENCES,
    max_chars: int = HARD_MAX_CHARS,
) -> str:
    """Generate an extractive summary for one article body.

    Args:
        text: Cleaned article body (paragraphs separated by ``\\n``).
        title: Optional headline; improves topical focus.
        max_sentences: Upper bound on how many sentences to keep.
        max_chars: Soft character ceiling. It is exceeded only when no
            shorter candidate exists, because cutting a sentence hurts
            accuracy more than being slightly long.

    Returns:
        A plain-text summary in the original sentence order. Empty string
        when the input has no usable text.
    """
    sentences = split_sentences(text)
    if not sentences:
        return ""
    if len(sentences) == 1:
        single = sentences[0]
        if not SENTENCE_END_RE.search(single):
            single = f"{single}."
        return _normalize_glyphs(_clip_to_words(single, ABSOLUTE_MAX_CHARS))

    weights = sentence_weights(sentences, title=title)
    chosen = _pick_sentences(sentences, weights, max_sentences, max_chars)
    summary = _render(sentences, chosen)

    # Only pathological input reaches this branch (one huge single sentence, or
    # every candidate far over budget). Dropping the last sentence keeps the
    # lead — which carries who/when/what — and the text grammatical.
    while len(summary) > ABSOLUTE_MAX_CHARS and len(chosen) > 1:
        chosen = chosen[:-1]
        summary = _render(sentences, chosen)
    if len(summary) > ABSOLUTE_MAX_CHARS:
        summary = _clip_to_words(summary, ABSOLUTE_MAX_CHARS)
    return _normalize_glyphs(summary)


def summarize_article(title: Optional[str], content: Optional[str]) -> str:
    """Convenience wrapper for the two fields stored in the database."""
    return summarize_text(content, title=title)


# ============================================================
# 六、缓存（网页层用，避免每个请求都重算）
# ============================================================

class SummaryCache:
    """Lazily compute and memoise one summary per article id.

    TextRank on a 119-article corpus takes a few hundred milliseconds in
    total, but doing it inside every request would still be wasteful, so the
    result is cached for the lifetime of the process.
    """

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path or DATABASE_FILE).expanduser().resolve()
        self._cache: Dict[str, str] = {}
        self._lock = threading.Lock()

    def get(
        self,
        article_id: str,
        content: Optional[str] = None,
        title: Optional[str] = None,
    ) -> str:
        """Return the summary for one article, computing it on first use.

        Args:
            article_id: Value of ``news.article_id``.
            content: Body text. When omitted the database is queried.
            title: Headline. When omitted the database is queried.

        Returns:
            The summary, or ``""`` when the article cannot be found.
        """
        with self._lock:
            if article_id in self._cache:
                return self._cache[article_id]

        if content is None or title is None:
            row = self._load(article_id)
            if row is None:
                return ""
            title = title if title is not None else row[0]
            content = content if content is not None else row[1]

        summary = summarize_article(title, content)
        with self._lock:
            self._cache[article_id] = summary
        return summary

    def many(self, article_ids: Sequence[str]) -> Dict[str, str]:
        """Summaries for several ids at once (one database round trip)."""
        missing = []
        with self._lock:
            result = {i: self._cache[i] for i in article_ids if i in self._cache}
            missing = [i for i in article_ids if i not in self._cache]

        if missing:
            rows = self._load_many(missing)
            for article_id, (title, content) in rows.items():
                result[article_id] = summarize_article(title, content)
            with self._lock:
                self._cache.update(result)
        return result

    def warm(self) -> Dict[str, object]:
        """Summarise the whole corpus once (startup / CLI use)."""
        rows = self._load_all()
        for article_id, (title, content) in rows.items():
            summary = summarize_article(title, content)
            with self._lock:
                self._cache[article_id] = summary
        return self.stats()

    def stats(self) -> Dict[str, object]:
        """Cached count and summary length distribution."""
        with self._lock:
            lengths = [len(s) for s in self._cache.values() if s]
        return {
            "cached": len(self._cache),
            "avg_chars": round(sum(lengths) / len(lengths)) if lengths else 0,
            "min_chars": min(lengths) if lengths else 0,
            "max_chars": max(lengths) if lengths else 0,
        }

    # -- database helpers -------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _load(self, article_id: str):
        if not self.db_path.is_file():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT title, content FROM news WHERE article_id = ?", (article_id,)
            ).fetchone()
        finally:
            conn.close()
        return (row["title"], row["content"]) if row else None

    def _load_many(self, article_ids: Sequence[str]) -> Dict[str, tuple]:
        if not article_ids or not self.db_path.is_file():
            return {}
        placeholders = ", ".join("?" for _ in article_ids)
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT article_id, title, content FROM news "
                f"WHERE article_id IN ({placeholders})",
                list(article_ids),
            ).fetchall()
        finally:
            conn.close()
        return {r["article_id"]: (r["title"], r["content"]) for r in rows}

    def _load_all(self) -> Dict[str, tuple]:
        if not self.db_path.is_file():
            return {}
        conn = self._connect()
        try:
            rows = conn.execute("SELECT article_id, title, content FROM news").fetchall()
        finally:
            conn.close()
        return {r["article_id"]: (r["title"], r["content"]) for r in rows}


_CACHE: Optional[SummaryCache] = None
_CACHE_LOCK = threading.Lock()


def get_summary_cache() -> SummaryCache:
    """Process-wide singleton, mirroring ``search.get_engine()``."""
    global _CACHE
    if _CACHE is None:
        with _CACHE_LOCK:
            if _CACHE is None:
                _CACHE = SummaryCache()
    return _CACHE


def summary_for(
    article_id: str,
    content: Optional[str] = None,
    title: Optional[str] = None,
) -> str:
    """Shortcut: ``get_summary_cache().get(...)``."""
    return get_summary_cache().get(article_id, content=content, title=title)


# ============================================================
# 七、命令行
# ============================================================

def _iter_articles(limit: Optional[int] = None):
    """Yield (article_id, title, old_summary, content) from the database."""
    conn = sqlite3.connect(str(DATABASE_FILE))
    conn.row_factory = sqlite3.Row
    try:
        sql = "SELECT article_id, title, summary, content FROM news ORDER BY date DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        for row in conn.execute(sql):
            yield row["article_id"], row["title"], row["summary"], row["content"]
    finally:
        conn.close()


def _words(text: str) -> set:
    return set(tokenize(text))


def _report_corpus(limit: Optional[int] = None, show: int = 0) -> Dict[str, object]:
    """Run the summariser over the corpus and collect statistics."""
    lengths: List[int] = []
    sentence_counts: List[int] = []
    word_overlap: List[float] = []
    identical = 0
    total = 0

    for article_id, title, old_summary, content in _iter_articles(limit):
        total += 1
        summary = summarize_article(title, content)
        if not summary:
            continue
        lengths.append(len(summary))
        sentence_counts.append(len(split_sentences(summary)))
        if old_summary:
            if summary.strip() == old_summary.strip():
                identical += 1
            a, b = _words(summary), _words(old_summary)
            if a and b:
                word_overlap.append(len(a & b) / len(a | b))
        if show and total <= show:
            print(f"\n[{total}] {article_id}  {title}")
            print(f"  旧摘要 : {old_summary}")
            print(f"  新摘要 : {summary}  ({len(summary)} chars)")

    return {
        "articles": total,
        "summarised": len(lengths),
        "avg_chars": round(sum(lengths) / len(lengths)) if lengths else 0,
        "min_chars": min(lengths) if lengths else 0,
        "max_chars": max(lengths) if lengths else 0,
        "avg_sentences": round(sum(sentence_counts) / len(sentence_counts), 1) if sentence_counts else 0,
        "identical": identical,
        "avg_word_overlap": round(sum(word_overlap) / len(word_overlap), 3) if word_overlap else 0.0,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Extractive news summarisation")
    parser.add_argument("--top", type=int, default=5, help="show N article comparisons (default 5)")
    parser.add_argument("--all", action="store_true", help="run the whole corpus and print statistics")
    parser.add_argument("--text", help="summarise this text instead of the corpus")
    parser.add_argument("--title", help="optional title for --text / --article")
    parser.add_argument("--article", help="summarise one article id")
    args = parser.parse_args(argv)

    if args.text:
        print(summarize_text(args.text, title=args.title))
        return 0

    if args.article:
        conn = sqlite3.connect(str(DATABASE_FILE))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT title, summary, content FROM news WHERE article_id = ?",
                (args.article,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            print(f"article not found: {args.article}", file=sys.stderr)
            return 1
        summary = summarize_article(args.title or row["title"], row["content"])
        print(f"标题 : {row['title']}")
        print(f"旧摘要 : {row['summary']}")
        print(f"新摘要 : {summary}  ({len(summary)} chars)")
        return 0

    if args.all:
        stats = _report_corpus()
    else:
        stats = _report_corpus(limit=args.top, show=args.top)

    print("\n" + "-" * 58)
    print(f"  文章数            : {stats['articles']}")
    print(f"  生成摘要          : {stats['summarised']}")
    print(f"  平均 / 最短 / 最长 : {stats['avg_chars']} / {stats['min_chars']} / {stats['max_chars']} 字符")
    print(f"  平均句子数        : {stats['avg_sentences']}")
    print(f"  与原摘要完全相同  : {stats['identical']} 篇")
    print(f"  与原摘要词重合度  : {stats['avg_word_overlap']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
