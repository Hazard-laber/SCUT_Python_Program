"""Tests for src/summarize.py — run with ``python -m unittest discover -v``.

Fixtures check segmentation, ranking and the length contract on small inputs,
plus one end-to-end run against the real database when it is available.
"""
from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.summarize import (  # noqa: E402
    ABSOLUTE_MAX_CHARS,
    DATABASE_FILE,
    MAX_SENTENCES,
    SummaryCache,
    build_similarity_matrix,
    rank_sentences,
    sentence_similarity,
    split_sentences,
    summarize_article,
    summarize_text,
    tokenize,
)

LEAD = ("On November 28, the national finals of the English speaking competition "
        "concluded in Tianjin.")
DETAIL = ("SCUT students won one first prize and two second prizes at the finals, "
          "which were organised by China Daily.")
BACKGROUND = ("Founded in 1952, SCUT is one of the leading universities in South China "
              "and is a comprehensive institution.")


class SentenceSplittingTests(unittest.TestCase):
    def test_abbreviation_and_initial_are_not_boundaries(self):
        sentences = split_sentences(
            "Dr. J. Smith of the U.S. team arrived on Monday. The visit lasted 3.5 days."
        )
        self.assertEqual(len(sentences), 2)
        self.assertTrue(sentences[0].startswith("Dr. J. Smith"))
        self.assertIn("3.5 days", sentences[1])

    def test_paragraph_break_ends_a_sentence_even_without_a_dot(self):
        sentences = split_sentences("The ceremony opened the week\nGuests toured the lab.")
        self.assertEqual(len(sentences), 2)

    def test_glued_punctuation_is_repaired(self):
        sentences = split_sentences("The team worked on synthetic biology.Relevant findings were published.")
        self.assertEqual(len(sentences), 2)

    def test_empty_input(self):
        self.assertEqual(split_sentences(""), [])
        self.assertEqual(split_sentences(None), [])


class ScoringTests(unittest.TestCase):
    def test_tokenize_drops_stopwords_and_punctuation(self):
        # "scut" is a stop word here: every article mentions it, so it carries
        # no discriminative signal.
        self.assertEqual(tokenize("The team of SCUT won, and the jury agreed."),
                         ["team", "won", "jury", "agreed"])

    def test_similarity_is_symmetric_and_positive(self):
        a = tokenize("SCUT students won the national competition")
        b = tokenize("SCUT students won a national competition")
        self.assertAlmostEqual(sentence_similarity(a, b), sentence_similarity(b, a))
        self.assertGreater(sentence_similarity(a, b), 0.0)
        self.assertEqual(sentence_similarity(a, []), 0.0)
        self.assertEqual(sentence_similarity(a, tokenize("completely unrelated words here")), 0.0)

    def test_matrix_is_symmetric_with_zero_diagonal(self):
        sentences = [LEAD, DETAIL, BACKGROUND]
        matrix = build_similarity_matrix(sentences)
        self.assertEqual(len(matrix), 3)
        for i in range(3):
            self.assertEqual(matrix[i][i], 0.0)
            for j in range(3):
                self.assertAlmostEqual(matrix[i][j], matrix[j][i])

    def test_rank_scores_sum_to_about_one(self):
        scores = rank_sentences(build_similarity_matrix([LEAD, DETAIL, BACKGROUND]))
        self.assertEqual(len(scores), 3)
        self.assertAlmostEqual(sum(scores), 1.0, places=3)
        self.assertTrue(all(s > 0 for s in scores))


class SummaryOutputTests(unittest.TestCase):
    def test_summary_keeps_the_lead_and_reads_as_whole_sentences(self):
        summary = summarize_text(f"{LEAD} {DETAIL} {BACKGROUND}", title="SCUT wins at the finals")
        self.assertTrue(summary.startswith(LEAD))
        self.assertGreater(len(summary), len(LEAD))
        self.assertEqual(summary.count(".") + summary.count("!"), len(split_sentences(summary)))

    def test_single_sentence_article_is_returned_unchanged(self):
        self.assertEqual(summarize_text("SCUT held a ceremony on Monday."),
                         "SCUT held a ceremony on Monday.")

    def test_empty_and_short_input(self):
        self.assertEqual(summarize_text(""), "")
        self.assertEqual(summarize_text(None), "")
        self.assertEqual(summarize_text("Short note"), "Short note.")

    def test_typographic_glyphs_that_render_as_boxes_are_normalized(self):
        # U+2011 (non-breaking hyphen) has no glyph in the default Windows
        # font stack, so the page would show "high□energy".
        single = "The centre built a high\u2011energy ball mill for powder preparation."
        self.assertNotIn("\u2011", summarize_text(single))
        self.assertIn("high-energy", summarize_text(single))

        multi = ("The centre built a high\u2011energy ball mill in April 2026. "
                 "It will be used for powder preparation and surface treatment.")
        self.assertNotIn("\u2011", summarize_text(multi))

    def test_no_sentence_is_cut_mid_word(self):
        long_sentence = "The research team " + ("worked on advanced materials and devices " * 20) + "in 2026."
        summary = summarize_text(long_sentence)
        self.assertLessEqual(len(summary), ABSOLUTE_MAX_CHARS + 1)
        self.assertFalse(summary.rstrip("…").endswith(" materia"))
        self.assertTrue(summary.endswith(("2026.", "…")))

    def test_sentence_count_is_bounded(self):
        text = " ".join(f"Sentence number {i} reports a separate detail about the project." for i in range(20))
        summary = summarize_text(text)
        self.assertLessEqual(len(split_sentences(summary)), MAX_SENTENCES)

    def test_caption_is_not_used_as_the_opening_sentence(self):
        content = ("Figure 1: The radical since 1907, reproduced from the archive. "
                   "The team published its findings in Nature Chemistry in 2026. "
                   "The new catalyst works at room temperature and pressure.")
        summary = summarize_text(content, title="Team publishes new catalyst in Nature Chemistry")
        self.assertFalse(summary.lower().startswith("figure"))

    def test_duplicate_sentences_are_not_repeated(self):
        summary = summarize_text(f"{LEAD} {LEAD} {DETAIL}")
        self.assertEqual(len(split_sentences(summary)), 2)


class ArticleAndCacheTests(unittest.TestCase):
    def test_summarize_article_handles_missing_title(self):
        summary = summarize_article(None, f"{LEAD} {DETAIL}")
        self.assertTrue(summary.startswith("On November 28"))

    def test_cache_is_stable_and_singleton_free(self):
        cache = SummaryCache(db_path=":memory:")
        first = cache.get("local", content=f"{LEAD} {DETAIL}", title="Finals")
        second = cache.get("local", content=f"{LEAD} {DETAIL}", title="Finals")
        self.assertEqual(first, second)
        self.assertEqual(cache.stats()["cached"], 1)

    def test_unknown_article_returns_empty_string(self):
        cache = SummaryCache(db_path=":memory:")
        self.assertEqual(cache.get("does-not-exist"), "")

    @unittest.skipUnless(DATABASE_FILE.is_file(), "corpus database not built")
    def test_corpus_summaries_respect_the_contract(self):
        connection = sqlite3.connect(str(DATABASE_FILE))
        try:
            rows = connection.execute(
                "SELECT article_id, title, content FROM news ORDER BY date DESC LIMIT 25"
            ).fetchall()
        finally:
            connection.close()

        self.assertTrue(rows, "corpus database is empty")
        for article_id, title, content in rows:
            summary = summarize_article(title, content)
            self.assertTrue(summary, article_id)
            self.assertLessEqual(len(summary), ABSOLUTE_MAX_CHARS + 1, article_id)
            self.assertNotIn("  ", summary.replace("\n", " "), article_id)
            self.assertGreaterEqual(len(split_sentences(summary)), 1, article_id)


if __name__ == "__main__":
    unittest.main()
