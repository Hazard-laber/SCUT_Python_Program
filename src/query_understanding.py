# -*- coding: utf-8 -*-
"""Query understanding for the SCUT news search UI.

Rule-based helpers that turn a natural-language question into
what the retrieval engine needs:

    - date expressions  -> date_from / date_to   (in 2025, November 2026, before 2025, last year, this month)
    - negation          -> exclude phrases        (without AI, excluding robots, except ...)
    - recency words     -> prefer_recent          (latest / recent / newest)
    - small synonym map -> expansion terms        (AI <-> artificial intelligence, cooperation <-> collaboration, ...)
    - typo              -> suggest_query()        (RapidFuzz against the indexed vocabulary)

The original wording is never mutated for display; only the search terms are
cleaned and expanded.  Keep the synonym table small and hand-checkable.
"""

from __future__ import annotations

from functools import lru_cache
from datetime import datetime, timezone
import calendar
from rapidfuzz import process, fuzz
import re
from dataclasses import dataclass, field
from datetime import date, timedelta


MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

def beijing_today():
    return datetime.now(timezone(timedelta(hours=8))).date()


_RECENCY_RE = re.compile(r"\b(?:most\s+recent|latest|recently(?:\s+published)?|recent|newest|lately|up[- ]to[- ]date)\b", re.I)
_NEGATION_RE = re.compile(r"\b(?:without|excluding|except(?:\s+for)?|unrelated\s+to|other\s+than|(?:that\s+)?(?:does\s+|do\s+)?not(?!\s+only\b)(?:\s+(?:involv(?:e|ing)|include|including|related\s+to|about))?)\s+([^,.;?!]+)", re.I)
_MONTH_RE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+((?:19|20)\d{2})\b", re.I)
_IN_YEAR_RE = re.compile(r"\b(?:in|from|during|for)\s+((?:19|20)\d{2})\b", re.I)
_BEFORE_RE = re.compile(r"\b(?:before|prior\s+to)\s+((?:19|20)\d{2})\b", re.I)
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
    today = beijing_today()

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

    if not date_from and not date_to:
        match = re.search(r"\b(?:19|20)\d{2}\b", text)
        if match:
            year = match.group()
            date_from, date_to = year + "-01-01", year + "-12-31"
            text = _cut(text, match.span())
        elif match := re.search(r"\b(?:last month|past (?:six|6) months)\b", text, re.I):
            end = today.replace(day=1) - timedelta(days=1)
            if match.group().lower() == "last month":
                start = end.replace(day=1)
            else:
                year, m = divmod(today.year * 12 + today.month - 7, 12)
                start = date(year, m+1, min(today.day, calendar.monthrange(year, m+1)[1]))
                end = today
            date_from, date_to = start.isoformat(), end.isoformat()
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


def _synonyms_for_phrase(phrase):
    aliases = {"ai": "artificial intelligence", "artificial intelligence": "AI"}
    return [aliases[phrase.lower()]] if phrase.lower() in aliases else []


def expansion_groups(text):
    """Each group contributes at most its best lexical alternative."""
    words = set(_WORD_RE.findall(text.lower()))
    groups = []
    if "ai" in words:
        groups.append(("artificial intelligence",))
    if "artificial intelligence" in text.lower():
        groups.append(("ai",))
    if words & {"cooperation", "collaboration", "partnership"}:
        groups.append(("cooperation", "collaboration", "partnership"))
    if words & {"speech", "speaking"} and words & {"contest", "competition"}:
        groups.append(("speaking competition", "speech contest"))
    if "back" in words and words & {"gave", "give", "handed"} and words & {
            "medals", "medal", "prizes", "awards", "alma"}:
        groups.append(("donate", "donated"))
    if "mud" in words and words & {"recycle", "recycling", "waste", "building", "reuse"}:
        groups.append(("slurry",))
    return groups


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

    return ParsedQuery(
        keywords=text,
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


@lru_cache(maxsize=1)
def _english():
    from spellchecker import SpellChecker
    return SpellChecker(language="en")


def suggest_query(query, vocabulary):
    """Offer a corpus spelling, never silently rewrite the original query."""
    vocab = sorted(vocabulary)
    def replace(match):
        word = match.group()
        key = word.lower()
        if (len(key) < 5 or word != key or key in vocabulary or key in _english()
                or not word.isalpha()):
            return word
        hit = process.extractOne(key, vocab, scorer=fuzz.ratio, score_cutoff=85)
        return hit[0] if hit else word
    fixed = re.sub(r"\b[A-Za-z]+\b", replace, query)
    return fixed if fixed != query else None
