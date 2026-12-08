#!/usr/bin/env python3
"""Smoke-test the team's unchanged Flask web app against the new search module.

Run from an integrated repository (containing src/web/app.py and templates):
    python tools/check_web_integration.py --expect-articles 119
Or target another checkout:
    python tools/check_web_integration.py --repo path/to/team-repo --db data/scut_news.db
No HTTP server or network access is needed; Flask's test_client exercises routes.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlencode

RESULT_KEYS = {
    "rank", "article_id", "title", "date", "url", "summary", "snippet",
    "highlights", "score", "score_bm25", "score_lsa",
}
API_KEYS = {
    "query", "mode", "sort", "total", "page", "pages", "per_page",
    "elapsed_ms", "results",
}


def check_repository(repo: Path, db_path: Path, expected: int | None = None, full_corpus: bool = False) -> dict:
    if not (repo / "src/web/app.py").is_file():
        raise FileNotFoundError("src/web/app.py is missing; merge these files into the team repository first.")
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as connection:
        count = connection.execute("SELECT COUNT(*) FROM news").fetchone()[0]
        corpus = connection.execute("SELECT article_id,title FROM news ORDER BY article_id").fetchall()
        article_id = connection.execute("SELECT article_id FROM news ORDER BY date DESC LIMIT 1").fetchone()
    if expected is not None and count != expected:
        raise AssertionError(f"Expected {expected} database rows, got {count}")
    if not article_id:
        raise AssertionError("Database has no article to exercise the detail route")

    # Configure both search and the existing detail/stats routes before import.
    os.environ["SCUT_NEWS_DB"] = str(db_path)
    sys.path.insert(0, str(repo))
    web = importlib.import_module("src.web.app")
    engine = web.get_engine()
    web.app.config.update(TESTING=True)
    client = web.app.test_client()
    checks: list[dict] = []

    def request(path: str, expected_status: int = 200):
        response = client.get(path)
        assert response.status_code == expected_status, (path, response.status_code)
        checks.append({"path": path, "status": response.status_code, "passed": True})
        return response

    def api(**params):
        payload = request("/api/search?" + urlencode(params)).get_json()
        assert isinstance(payload, dict) and API_KEYS <= payload.keys(), payload
        assert all(RESULT_KEYS <= row.keys() for row in payload["results"]), payload
        assert len(payload["results"]) <= payload["per_page"]
        return payload

    request("/")
    request("/search?q=clean+energy")
    request("/stats")
    health = request("/healthz").get_json()
    assert health["ok"] is True and health["articles"] == count, health
    assert engine.stats()["articles"] == count, engine.stats()
    detail = request("/article/" + article_id[0])
    assert detail.content_type.startswith("text/html")
    request("/article/__missing_article__", 404)
    request("/__missing_route__", 404)
    for mode in ("bm25", "lsa", "hybrid"):
        payload = api(q="international cooperation", mode=mode)
        assert payload["mode"] == mode and payload["total"] > 0, payload
        scores = [row["score"] for row in payload["results"]]
        assert scores == sorted(scores, reverse=True), scores
        for row in payload["results"]:
            assert row["url"].startswith(("http://", "https://"))
            assert row["article_id"] and row["title"] and row["snippet"]

    invalid = api(q="energy", mode="evil", page=99999)
    assert invalid["mode"] == "hybrid" and invalid["page"] == invalid["pages"], invalid
    negative = api(q="energy", page=-10)
    assert negative["page"] == 1, negative
    empty = api(q="")
    assert empty["total"] == 0 and empty["results"] == [], empty
    future = api(q="energy", date_from="2099-01-01")
    assert future["total"] == 0, future
    dates = api(q="research", date_from="2026-01-01", date_to="2026-12-31", sort="date")
    assert all("2026-01-01" <= row["date"] <= "2026-12-31" for row in dates["results"]), dates
    assert [row["date"] for row in dates["results"]] == sorted(
        [row["date"] for row in dates["results"]], reverse=True
    ), dates
    bad_date = api(q="energy", date_from="invalid")
    assert bad_date["total"] == negative["total"], bad_date
    coverage = 0
    if full_corpus:
        # Known-item round trips check integration coverage, not semantic accuracy.
        for target_id, title in corpus:
            payload = api(q=title, mode="bm25")
            assert target_id in {row["article_id"] for row in payload["results"]}, target_id
            request("/article/" + target_id)
            coverage += 1
    return {
        "passed": True, "database_articles": count, "indexed_articles": health["articles"],
        "lsa_enabled": health["lsa"], "known_item_coverage": coverage,
        "checks_passed": len(checks), "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--db", type=Path, default=Path("data/scut_news.db"))
    parser.add_argument("--expect-articles", type=int)
    parser.add_argument("--full-corpus", action="store_true", help="Check every title through API and detail routes (coverage, not accuracy)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    db_path = (args.db if args.db.is_absolute() else repo / args.db).resolve()
    try:
        report = check_repository(repo, db_path, args.expect_articles, args.full_corpus)
    except (AssertionError, ImportError, OSError, sqlite3.Error) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
