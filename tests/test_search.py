"""Run from the package root with ``python -m unittest discover -v``.

Small fixtures verify retrieval behavior and failure handling. They do not
measure relevance on the real corpus; use evaluation/qrels.json for that.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.search import SearchEngine  # noqa: E402


def article(article_id: str, title: str, content: str, date="2026-11-01", **extra):
    result = {
        "id": article_id,
        "title": title,
        "content": content,
        "date": date,
        "url": f"https://www.scut.edu.cn/en/{article_id}/page.htm",
        "summary": content[:200],
    }
    result.update(extra)
    return result


SAMPLE = [
    article("solar_title", "Solar advances", "Students describe a successful experiment.", "2026-11-02"),
    article("solar_body", "Experimental advances", "Solar evidence describes a successful experiment.", "2026-11-01"),
    article("battery", "New batteries", "Students build rechargeable batteries for clean energy.", "2026-10-30"),
    article("culture", "Cultural festival", "Overseas students celebrate art and language exchange.", None),
    article("medicine", "Cancer treatment", "Researchers develop a new tumor immunotherapy.", "2026-10-01"),
]


class SearchContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "news.json"
        self.write_json(SAMPLE)
        self.engine = SearchEngine.from_json(self.source, enable_lsa=False)

    def write_json(self, records):
        self.source.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")

    def ids(self, query, **kwargs):
        return [r.article_id for r in self.engine.search(query, **kwargs)]

    def test_stats_exposes_existing_frontend_contract(self):
        stats = self.engine.stats()
        for key in ("articles", "date_min", "date_max", "lsa_enabled", "modes", "hybrid_weights"):
            self.assertIn(key, stats)
        self.assertEqual(stats["articles"], len(SAMPLE))
        self.assertEqual(stats["date_min"], "2026-10-01")
        self.assertEqual(stats["date_max"], "2026-11-02")
        self.assertFalse(stats["lsa_enabled"])
        self.assertIn("lsa_reason", stats)

    def test_empty_stopword_and_unknown_queries_return_no_results(self):
        for mode in ("bm25", "lsa", "hybrid"):
            for query in ("", "   ", "the and or", "xqzvbnmnonexistent"):
                with self.subTest(mode=mode, query=query):
                    self.assertEqual(self.engine.search(query, mode=mode), [])

    def test_case_and_punctuation_do_not_change_keyword_ranking(self):
        self.assertEqual(self.ids("solar", mode="bm25"), self.ids("SOLAR!!!", mode="bm25"))

    def test_plural_normalization_retrieves_battery_and_student(self):
        self.assertIn("battery", self.ids("battery", mode="bm25"))
        self.assertIn("battery", self.ids("student", mode="bm25"))

    def test_title_match_is_weighted_above_equivalent_body_match(self):
        ranked = self.ids("solar", mode="bm25")
        self.assertEqual(set(ranked), {"solar_title", "solar_body"})
        self.assertLess(ranked.index("solar_title"), ranked.index("solar_body"))

    def test_result_fields_are_json_serializable_and_scores_are_finite(self):
        results = self.engine.search("solar experiment", top_k=100, mode="hybrid")
        self.assertTrue(results)
        expected = {"rank", "article_id", "title", "date", "url", "summary", "snippet", "highlights", "score", "score_bm25", "score_lsa"}
        for rank, result in enumerate(results, 1):
            row = result.to_dict()
            self.assertTrue(expected.issubset(row))
            self.assertEqual(row["rank"], rank)
            self.assertIsInstance(row["highlights"], list)
            for key in ("score", "score_bm25", "score_lsa"):
                self.assertTrue(math.isfinite(row[key]))
            json.dumps(row, allow_nan=False)
        self.assertEqual([r.score for r in results], sorted((r.score for r in results), reverse=True))

    def test_top_k_zero_negative_and_above_corpus_size(self):
        for top_k in (0, -1, -50):
            self.assertEqual(self.engine.search("solar", top_k=top_k), [])
        self.assertEqual(len(self.engine.search("solar", top_k=1)), 1)
        self.assertLessEqual(len(self.engine.search("solar", top_k=1000)), len(SAMPLE))

    def test_invalid_mode_is_a_clear_error(self):
        with self.assertRaises(ValueError):
            self.engine.search("solar", mode="not_a_search_mode")

    def test_date_filters_include_boundaries_and_exclude_unknown_dates(self):
        result = self.ids("solar", mode="bm25", date_from="2026-11-01", date_to="2026-11-01")
        self.assertEqual(result, ["solar_body"])
        result = self.ids("students", mode="bm25", date_from="2026-10-30", date_to="2026-11-02")
        self.assertIn("battery", result)
        self.assertIn("solar_title", result)
        self.assertNotIn("culture", result)

    def test_stable_ties_across_searches_and_reloads(self):
        records = [article("b", "Identical solar report", "Solar cells generate electricity."),
                   article("a", "Identical solar report", "Solar cells generate electricity.")]
        self.write_json(records)
        self.engine.reload()
        first = [(r.article_id, r.score) for r in self.engine.search("solar", mode="bm25")]
        self.assertEqual(len(first), 2)
        self.assertEqual(first[0][1], first[1][1])
        self.assertEqual(first, [(r.article_id, r.score) for r in self.engine.search("solar", mode="bm25")])
        self.engine.reload()
        self.assertEqual(first, [(r.article_id, r.score) for r in self.engine.search("solar", mode="bm25")])

    def test_reload_replaces_deleted_articles_and_adds_new_ones(self):
        self.write_json([article("new", "Robotics laboratory", "Robots support autonomous navigation.")])
        stats = self.engine.reload()
        self.assertEqual(stats["articles"], 1)
        self.assertEqual(self.ids("solar", mode="bm25"), [])
        self.assertEqual(self.ids("robotics", mode="bm25"), ["new"])

    def test_failed_reload_keeps_last_successful_index_usable(self):
        before = self.ids("solar", mode="bm25")
        self.source.write_text("{broken JSON", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.engine.reload()
        self.assertEqual(self.ids("solar", mode="bm25"), before)
        self.assertEqual(self.engine.stats()["articles"], len(SAMPLE))

    def test_html_scripts_entities_and_literal_newlines_are_cleaned(self):
        self.write_json([article("html", "<b>Battery</b> &amp; energy", "<script>secretpayload</script><style>hiddenpayload</style><p>Battery&nbsp; research</p>\\n<p>Energy\u200b storage.</p>")])
        self.engine.reload()
        result = self.engine.search("battery", mode="bm25")[0].to_dict()
        self.assertEqual(result["title"], "Battery & energy")
        self.assertNotIn("<p>", result["snippet"])
        self.assertNotIn("&nbsp;", result["snippet"])
        self.assertNotIn("\\n", result["snippet"])
        self.assertNotIn("\u200b", result["snippet"])
        self.assertEqual(self.ids("secretpayload hiddenpayload", mode="bm25"), [])

    def test_duplicate_urls_and_invalid_records_do_not_pollute_index(self):
        valid = article("one", "Battery report", "Battery storage research.")
        duplicate = dict(valid, id="other")
        self.write_json([valid, duplicate, {}, None, "bad", article("empty", "", "Text."), article("blank", "Title", "")])
        self.engine.reload()
        self.assertEqual(self.engine.stats()["articles"], 1)
        self.assertEqual(len(self.engine.search("battery", mode="bm25")), 1)

    def test_malformed_url_is_skipped_without_discarding_valid_records(self):
        self.write_json([
            article("malformed", "Broken link", "Battery article.", url="https://["),
            article("valid", "Battery research", "Battery storage advances."),
        ])
        self.engine.reload()
        self.assertEqual(self.engine.stats()["articles"], 1)
        self.assertEqual(self.engine.stats()["skipped_records"], 1)
        self.assertEqual(self.ids("battery", mode="bm25"), ["valid"])

    def test_invalid_date_becomes_unknown_without_losing_article(self):
        self.write_json([article("dated", "Battery report", "Battery storage.", "2026-02-31")])
        self.engine.reload()
        self.assertIsNone(self.engine.search("battery", mode="bm25")[0].date)

    def test_empty_corpus_is_searchable_without_lsa_failure(self):
        self.write_json([])
        engine = SearchEngine.from_json(self.source)
        self.assertEqual(engine.stats()["articles"], 0)
        self.assertEqual(engine.search("research"), [])

    def test_wrong_top_level_json_is_rejected(self):
        self.source.write_text('"not an array"', encoding="utf-8")
        with self.assertRaises(ValueError):
            SearchEngine.from_json(self.source, enable_lsa=False)

    def test_missing_database_does_not_create_an_empty_file(self):
        missing = self.base / "does_not_exist.db"
        with self.assertRaises((FileNotFoundError, sqlite3.Error, ValueError)):
            SearchEngine(db_path=missing, enable_lsa=False)
        self.assertFalse(missing.exists())

    def test_sqlite_input_preserves_frontend_article_ids(self):
        database = self.base / "news.db"
        with sqlite3.connect(database) as conn:
            conn.execute("CREATE TABLE news (id INTEGER PRIMARY KEY, article_id TEXT, title TEXT, date TEXT, url TEXT, content TEXT, summary TEXT, word_count INTEGER, crawled_at TEXT, stored_at TEXT)")
            conn.execute("INSERT INTO news VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (7, "c640a123", "Solar energy report", "2026-11-01", "https://www.scut.edu.cn/en/c640a123/page.htm", "Solar cells store energy.", "Solar summary", 5, "", ""))
        engine = SearchEngine(db_path=database, enable_lsa=False)
        result = engine.search("solar", mode="bm25")[0]
        self.assertEqual(result.article_id, "c640a123")
        self.assertEqual(result.summary, "Solar summary")
        self.assertEqual(result.url, "https://www.scut.edu.cn/en/c640a123/page.htm")

    def test_committed_wal_update_is_reported_and_reload_reads_new_content(self):
        database = self.base / "wal_news.db"
        writer = sqlite3.connect(database)
        self.addCleanup(writer.close)
        self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE news (article_id TEXT, title TEXT, date TEXT, url TEXT, content TEXT, summary TEXT)")
        writer.execute("INSERT INTO news VALUES (?, ?, ?, ?, ?, ?)", ("wal", "Solar research", "2026-11-01", "https://www.scut.edu.cn/en/wal/page.htm", "Solar cells generate electricity.", "Solar summary"))
        writer.commit()
        engine = SearchEngine(db_path=database, enable_lsa=False)
        self.assertFalse(engine.stats()["source_changed"])
        main_stamp = (database.stat().st_mtime_ns, database.stat().st_size)
        writer.execute("UPDATE news SET title=?, content=? WHERE article_id=?", ("Robotics research", "Robotics supports autonomous navigation.", "wal"))
        writer.commit()
        self.assertTrue(Path(str(database) + "-wal").is_file())
        self.assertEqual(main_stamp, (database.stat().st_mtime_ns, database.stat().st_size))
        self.assertTrue(engine.stats()["source_changed"])
        self.assertTrue(engine.search("solar", mode="bm25"))
        engine.reload()
        self.assertFalse(engine.stats()["source_changed"])
        self.assertEqual(engine.search("solar", mode="bm25"), [])
        self.assertEqual([r.article_id for r in engine.search("robotics", mode="bm25")], ["wal"])

    def test_semantic_request_falls_back_transparently_when_disabled(self):
        expected = [(r.article_id, r.score) for r in self.engine.search("solar", mode="bm25")]
        actual = [(r.article_id, r.score) for r in self.engine.search("solar", mode="lsa")]
        self.assertEqual(actual, expected)

    def test_cli_runs_outside_project_directory(self):
        process = subprocess.run([sys.executable, str(ROOT / "src/search.py"), "solar", "--data", str(self.source), "--mode", "bm25", "--top", "2", "--json"], cwd=self.base, env=os.environ.copy(), text=True, capture_output=True, timeout=45)
        self.assertEqual(process.returncode, 0, process.stderr)
        payload = json.loads(process.stdout)
        rows = payload["results"] if isinstance(payload, dict) else payload
        self.assertEqual(len(rows), 2)
        self.assertIn("solar_title", {row["article_id"] for row in rows})

    def test_keyword_search_runs_with_only_the_standard_library(self):
        # -I -S excludes PYTHONPATH and site-packages, exercising the dependency
        # boundary in a fresh interpreter rather than patching engine internals.
        script = (
            "import json,sys; "
            "sys.path.insert(0,sys.argv[1]); "
            "from src.search import SearchEngine; "
            "e=SearchEngine.from_json(sys.argv[2]); "
            "print(json.dumps({'lsa':e.stats()['lsa_enabled'],"
            "'ids':[r.article_id for r in e.search('solar',mode='hybrid')]}))"
        )
        process = subprocess.run([sys.executable, "-I", "-S", "-c", script, str(ROOT), str(self.source)], cwd=self.base, text=True, capture_output=True, timeout=45)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertFalse(result["lsa"])
        self.assertEqual(set(result["ids"]), {"solar_title", "solar_body"})


class OptionalSemanticTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("sklearn") is not None, "scikit-learn is optional")
    def test_lsa_builds_and_returns_finite_ranked_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "news.json"
            path.write_text(json.dumps(SAMPLE), encoding="utf-8")
            engine = SearchEngine.from_json(path, enable_lsa=True)
            self.assertTrue(engine.stats()["lsa_enabled"], engine.stats().get("lsa_reason"))
            for mode in ("lsa", "hybrid"):
                rows = engine.search("rechargeable battery energy", mode=mode)
                self.assertTrue(rows)
                self.assertIn("battery", [r.article_id for r in rows])
                self.assertTrue(all(math.isfinite(r.score_lsa) for r in rows))


class RealCorpusSmokeTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / "data/news.json").is_file(), "sample corpus not installed")
    def test_member_two_corpus_loads_without_network_access(self):
        engine = SearchEngine.from_json(ROOT / "data/news.json", enable_lsa=False)
        # The source has 120 records, including one video page with no body.
        # Keep that upstream record intact and disclose its exclusion.
        self.assertEqual(engine.stats()["input_records"], 120)
        self.assertEqual(engine.stats()["articles"], 119)
        self.assertEqual(engine.stats()["skipped_records"], 1)
        rows = engine.search("international cooperation", top_k=5, mode="bm25")
        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(row.article_id.startswith("c640a"))
            self.assertTrue(row.url.startswith("https://www.scut.edu.cn/en/"))
            self.assertTrue(row.title)


if __name__ == "__main__":
    unittest.main()
