# -*- coding: utf-8 -*-
"""Query understanding for the SCUT news search UI.

Rule-based, dependency-free helpers that turn a natural-language question into
what the retrieval engine needs:

    - date expressions  -> date_from / date_to   (in 2025, November 2026, before 2025, last year, this month)
    - negation          -> exclude phrases        (without AI, excluding robots, except ...)
    - recency words     -> prefer_recent          (latest / recent / newest)
    - small synonym map -> expansion terms        (AI <-> artificial intelligence, cooperation <-> collaboration, ...)
    - typo              -> suggest_query()        (difflib against the indexed vocabulary)

The original wording is never mutated for display; only the search terms are
cleaned and expanded.  Keep the synonym table small and hand-checkable.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Sequence

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

# query term -> expansion terms.  Deliberately small and from the report's examples.
TOKEN_SYNONYMS = {
    "ai": ("artificial", "intelligence"),
    "artificial": ("ai",),
    "intelligence": ("ai",),
    "cooperation": ("collaboration", "partnership"),
    "collaboration": ("cooperation", "partnership"),
    "partnership": ("cooperation", "collaboration"),
    "contest": ("competition",),
    "competition": ("contest",),
    "speech": ("speaking",),
    "speaking": ("speech",),
    "mud": ("slurry",),
    "shot": ("injectable", "osteoarthritis"),
    "knee": ("osteoarthritis",),
}

_RECENCY_RE = re.compile(r"\b(?:latest|recent|newest|most\s+recent)\b", re.I)
_NEGATION_RE = re.compile(r"\b(?:without|excluding|except)\s+([^,.;?!]+)", re.I)
_MONTH_RE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{4})\b", re.I)
_IN_YEAR_RE = re.compile(r"\b(?:in|from|during)\s+(\d{4})\b", re.I)
_BEFORE_RE = re.compile(r"\b(?:before|prior\s+to)\s+(\d{4})\b", re.I)
_LAST_YEAR_RE = re.compile(r"\blast\s+year\b", re.I)
_THIS_MONTH_RE = re.compile(r"\bthis\s+month\b", re.I)
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'-]*")


@dataclass
class ParsedQuery:
    """What the search should do, without changing what the user typed."""

    keywords: str
    date_from: str | None = None
    date_to: str | None = None
    excludes: list[str] = field(default_factory=list)
    prefer_recent: bool = False
    base: str = ""


def _cut(text: str, span: tuple[int, int]) -> str:
    return (text[:span[0]] + " " + text[span[1]:]).strip()


def _extract_dates(text: str) -> tuple[str, str | None, str | None]:
    """Pull one date condition out of the query and remove its wording."""
    date_from = date_to = None
    today = date.today()

    match = _MONTH_RE.search(text)
    if match:
        month = MONTHS[match.group(1).lower()]
        year = int(match.group(2))
        first = date(year, month, 1)
        last = first.replace(day=28) + timedelta(days=4)
        last = last - timedelta(days=last.day)
        date_from, date_to = first.isoformat(), last.isoformat()
        text = _cut(text, match.span())

    if not date_from and not date_to:
        match = _IN_YEAR_RE.search(text)
        if match:
            year = int(match.group(1))
            date_from, date_to = f"{year}-01-01", f"{year}-12-31"
            text = _cut(text, match.span())

    if not date_from and not date_to:
        match = _BEFORE_RE.search(text)
        if match:
            date_to = f"{int(match.group(1)) - 1}-12-31"
            text = _cut(text, match.span())

    if not date_from and not date_to:
        match = _LAST_YEAR_RE.search(text)
        if match:
            year = today.year - 1
            date_from, date_to = f"{year}-01-01", f"{year}-12-31"
            text = _cut(text, match.span())

    if not date_from and not date_to:
        match = _THIS_MONTH_RE.search(text)
        if match:
            date_from, date_to = today.replace(day=1).isoformat(), today.isoformat()
            text = _cut(text, match.span())

    return text, date_from, date_to


def _extract_excludes(text: str) -> tuple[str, list[str]]:
    """Pull 'without X' / 'excluding X' / 'except X' phrases out of the query."""
    excludes: list[str] = []
    for match in _NEGATION_RE.finditer(text):
        phrase = match.group(1).strip(" \"'")
        if not phrase or phrase.lower().startswith("only"):
            continue
        for part in re.split(r"\b(?:and|or)\b", phrase, flags=re.I):
            part = part.strip()
            if not part:
                continue
            excludes.append(part)
            excludes.extend(_synonyms_for_phrase(part))
    excludes = list(dict.fromkeys(excludes))
    if excludes:
        text = _NEGATION_RE.sub(" ", text)
    return text, excludes


def _synonyms_for_phrase(phrase: str) -> list[str]:
    words = [w.lower() for w in _WORD_RE.findall(phrase)]
    out: list[str] = []
    for word in words:
        synonyms = TOKEN_SYNONYMS.get(word)
        if synonyms:
            out.append(" ".join(synonyms))          # "AI" -> "artificial intelligence"
    return out


def _expand(text: str) -> str:
    """Append a few hand-picked synonyms to the cleaned query text."""
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if not words:
        return text
    extra: list[str] = []
    word_set = set(words)

    for word in words:
        for synonym in TOKEN_SYNONYMS.get(word, ()):
            if synonym not in word_set and synonym not in extra:
                extra.append(synonym)

    # "gave ... back" -> donate.  Only when both words are present.
    if {"gave", "give", "given", "gives"} & word_set and "back" in word_set:
        if "donate" not in extra:
            extra.append("donate")

    return " ".join([text, *extra]).strip() if extra else text


def parse_query(query: str) -> ParsedQuery:
    """Parse time, negation and recency cues; expand a small synonym set."""
    text = (query or "").strip()
    if not text:
        return ParsedQuery(keywords="")

    text, date_from, date_to = _extract_dates(text)

    match = _RECENCY_RE.search(text)
    prefer_recent = bool(match)
    if match:
        text = _RECENCY_RE.sub(" ", text)

    text, excludes = _extract_excludes(text)
    text = re.sub(r"\s+", " ", text).strip()
    keywords = _expand(text)

    return ParsedQuery(
        keywords=keywords,
        date_from=date_from,
        date_to=date_to,
        excludes=excludes,
        prefer_recent=prefer_recent,
        base=text,
    )


def merge_date_filters(
    a_from: str | None,
    a_to: str | None,
    b_from: str | None,
    b_to: str | None,
) -> tuple[str | None, str | None, bool]:
    """Intersect manual date inputs with dates parsed from the question."""
    starts = [value for value in (a_from, b_from) if value]
    ends = [value for value in (a_to, b_to) if value]
    date_from = max(starts) if starts else None
    date_to = min(ends) if ends else None
    conflict = bool(date_from and date_to and date_from > date_to)
    return date_from, date_to, conflict


def suggest_query(query: str, vocabulary: Sequence[str] | set[str]) -> str | None:
    """Return a corrected query when a long unknown word has a close match."""
    try:
        from src.search import tokenize
    except Exception:                                   # pragma: no cover
        return None

    vocab = set(vocabulary)
    if not vocab:
        return None
    changed = False

    def repl(match: re.Match) -> str:
        nonlocal changed
        word = match.group(0)
        lower = word.lower()
        lemmas = tokenize(lower)
        if not lemmas or lemmas[0] in vocab:
            return word
        if len(lower) < 5:
            return word
        hit = difflib.get_close_matches(lemmas[0], vocab, n=1, cutoff=0.8)
        if hit:
            changed = True
            return hit[0]
        return word

    fixed = _WORD_RE.sub(repl, query)
    return fixed if changed and fixed != query else None
