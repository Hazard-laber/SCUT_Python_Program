"""Known-value metric checks and end-to-end data bridge safety tests."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluate_search import retrieval_metrics  # noqa: E402
from src.search import SearchEngine  # noqa: E402
from tools.prepare_search_data import prepare_database  # noqa: E402


class RetrievalMetricTests(unittest.TestCase):
    def test_precision_uses_fixed_k_when_only_one_result_is_returned(self):
        measured = retrieval_metrics(["a"], {"a": 3, "b": 2}, 5)
        self.assertAlmostEqual(measured["precision@5"], 0.2)
        self.assertAlmostEqual(measured["recall@5"], 0.5)
        self.assertAlmostEqual(measured["rr@5"], 1.0)
        self.assertAlmostEqual(measured["ap@5"], 0.5)
        self.assertEqual(measured["top1_relevant"], 1)

    def test_reciprocal_rank_and_average_precision_stop_at_k(self):
        measured = retrieval_metrics(["miss", "a", "b", "c"], {"a": 3, "b": 2, "c": 1}, 2)
        self.assertAlmostEqual(measured["precision@2"], 0.5)
        self.assertAlmostEqual(measured["recall@2"], 1 / 3)
        self.assertAlmostEqual(measured["rr@2"], 0.5)
        self.assertAlmostEqual(measured["ap@2"], 1 / 6)
        self.assertEqual(measured["top1_relevant"], 0)
        outside_cutoff = retrieval_metrics(["miss", "another_miss", "a"], {"a": 3}, 2)
        self.assertEqual(outside_cutoff["rr@2"], 0.0)
        self.assertEqual(outside_cutoff["ap@2"], 0.0)

    def test_ndcg_distinguishes_relevance_grades(self):
        # Graded gains are 7 and 1. Swapping their ideal order yields the
        # independently calculated nDCG = 0.7098097413968655.
        measured = retrieval_metrics(["low", "high"], {"high": 3, "low": 1}, 2)
        self.assertAlmostEqual(measured["ndcg@2"], 0.7098097413968655)
        self.assertEqual(measured["precision@2"], 1.0)
        ideal = retrieval_metrics(["high", "low"], {"high": 3, "low": 1}, 2)
        self.assertAlmostEqual(ideal["ndcg@2"], 1.0)

    def test_empty_relevance_and_empty_results_have_finite_zero_metrics(self):
        for ids, relevance in (([], {}), (["irrelevant"], {}), ([], {"a": 3})):
            self.assertTrue(all(value == 0 for value in retrieval_metrics(ids, relevance, 5).values()))


class DataBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.source = self.directory / "news.json"
        self.output = self.directory / "news.db"
        self.source.write_text(json.dumps([{
            "id": "sample", "title": "Battery research", "date": "2026-11-01",
            "url": "https://www.scut.edu.cn/en/sample/page.htm",
            "content": "<p>Battery&nbsp;storage.</p>\\n<p>Clean energy research.</p>",
            "summary": "Battery storage.", "crawled_at": "2026-12-07 12:00:00",
        }]), encoding="utf-8")

    def test_existing_database_requires_explicit_replacement(self):
        prepare_database(self.source, self.output)
        previous = self.output.read_bytes()
        with self.assertRaises(FileExistsError):
            prepare_database(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), previous)

    def test_failed_publication_preserves_existing_database_and_removes_temporary_file(self):
        prepare_database(self.source, self.output)
        previous = self.output.read_bytes()
        # Simulate a filesystem failure after the replacement database has
        # been built; users must retain their last complete database.
        with patch("tools.prepare_search_data.os.replace", side_effect=OSError("simulated publication failure")):
            with self.assertRaises(OSError):
                prepare_database(self.source, self.output, replace=True)
        self.assertEqual(self.output.read_bytes(), previous)
        with sqlite3.connect(self.output) as connection:
            self.assertEqual(connection.execute("SELECT article_id FROM news").fetchone()[0], "sample")
        self.assertEqual(list(self.directory.glob(".search-data-*")), [])

    @unittest.skipUnless((ROOT / "data/news.json").is_file(), "sample corpus not installed")
    def test_real_corpus_schema_and_json_sqlite_retrieval_agree(self):
        source = ROOT / "data/news.json"
        source_bytes = source.read_bytes()
        upstream = json.loads(source_bytes)
        expected = {row["id"]: row for row in upstream if row["content"].strip()}
        report = prepare_database(source, self.output)
        self.assertEqual(report["input_records"], 120)
        self.assertEqual(report["written"], 119)
        self.assertEqual(report["skipped"], 1)
        self.assertEqual(source.read_bytes(), source_bytes)
        with sqlite3.connect(self.output) as connection:
            connection.row_factory = sqlite3.Row
            columns = {row[1] for row in connection.execute("PRAGMA table_info(news)")}
            self.assertTrue({"id", "article_id", "title", "date", "url", "content", "summary", "word_count", "crawled_at", "stored_at"}.issubset(columns))
            rows = connection.execute("SELECT * FROM news").fetchall()
            self.assertEqual(len(rows), 119)
            self.assertEqual({row["article_id"] for row in rows}, set(expected))
            self.assertEqual(len({row["url"] for row in rows}), 119)
            for row in rows:
                original = expected[row["article_id"]]
                self.assertEqual(row["url"], original["url"])
                self.assertEqual(row["date"], original["date"])
                self.assertEqual(row["crawled_at"], original["crawled_at"])
                self.assertTrue(row["title"])
                self.assertTrue(row["stored_at"])
                self.assertGreater(row["word_count"], 0)
                self.assertLessEqual(len(row["summary"]), 200)
                self.assertNotIn("\\n", row["content"])
                self.assertNotIn("\u200b", row["content"])
        json_engine = SearchEngine.from_json(source)
        sqlite_engine = SearchEngine(db_path=self.output)
        for mode in ("bm25", "lsa", "hybrid"):
            for query in ("international cooperation", "lithium batteries", "tumor immunotherapy"):
                with self.subTest(mode=mode, query=query):
                    json_rows = json_engine.search(query, top_k=5, mode=mode)
                    sqlite_rows = sqlite_engine.search(query, top_k=5, mode=mode)
                    self.assertEqual([row.article_id for row in json_rows], [row.article_id for row in sqlite_rows])
                    for left, right in zip(json_rows, sqlite_rows):
                        self.assertEqual((left.title, left.date, left.url), (right.title, right.date, right.url))
                        self.assertAlmostEqual(left.score, right.score, places=12)


if __name__ == "__main__":
    unittest.main()
