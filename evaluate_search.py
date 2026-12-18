"""Reproduce preliminary retrieval evaluation on the frozen source-reviewed qrels."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import time

IMPORT_START = time.perf_counter()
from src.search import SearchEngine  # noqa: E402
IMPORT_MS = (time.perf_counter() - IMPORT_START) * 1000
ROOT = Path(__file__).resolve().parent


def retrieval_metrics(ids: list[str], relevance: dict[str, int], k: int) -> dict:
    """Unreturned slots count as misses in P@k; RR/AP are explicitly truncated."""
    relevant = {key for key, grade in relevance.items() if grade > 0}
    selected = ids[:k]
    hits = [index for index, article_id in enumerate(selected, 1) if article_id in relevant]
    dcg = sum((2 ** relevance.get(article_id, 0) - 1) / math.log2(index + 1)
              for index, article_id in enumerate(selected, 1))
    ideal = sum((2 ** grade - 1) / math.log2(index + 1)
                for index, grade in enumerate(sorted(relevance.values(), reverse=True)[:k], 1))
    return {
        f"precision@{k}": len(hits) / k,
        f"recall@{k}": len(hits) / len(relevant) if relevant else 0.0,
        f"rr@{k}": 1 / hits[0] if hits else 0.0,
        f"ndcg@{k}": dcg / ideal if ideal else 0.0,
        f"ap@{k}": sum(count / rank for count, rank in enumerate(hits, 1)) / len(relevant) if relevant else 0.0,
        "top1_relevant": int(bool(selected) and selected[0] in relevant),
    }


def _percentile(values: list[float], p: float) -> float:
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)] if values else 0.0


def evaluate(data: Path, qrels_path: Path, k: int, no_lsa: bool = False) -> dict:
    if k <= 0:
        raise ValueError("k must be positive")
    qrels = json.loads(qrels_path.read_text(encoding="utf-8"))
    source_hash = hashlib.sha256(data.read_bytes()).hexdigest()
    # Accept the verified 65bd92f corpus independently of line endings.
    canonical = json.dumps(json.loads(data.read_text(encoding="utf-8")),
                           sort_keys=True, ensure_ascii=False).encode()
    known = "359350c8a572971db392148df5636f5337e90badf0d8f1d020d913445f5e75ed"
    if source_hash != qrels["metadata"]["corpus_sha256"] and hashlib.sha256(canonical).hexdigest() != known:
        raise ValueError("Corpus bytes differ from the frozen qrels. Review labels for the new corpus first.")
    engine = SearchEngine.from_json(data, enable_lsa=not no_lsa)
    # Validate all ground-truth record IDs independently of retrieval results.
    from src.search import load_articles
    available = {article.article_id for article in load_articles(data)[0]}
    queries = qrels["queries"]
    if len({q["id"] for q in queries}) != len(queries):
        raise ValueError("Duplicate query IDs")
    for query in queries:
        if set(query["relevance"]) - available:
            raise ValueError(f"Query {query['id']} labels unavailable articles")
        if any(not isinstance(g, int) or g not in (1, 2, 3) for g in query["relevance"].values()):
            raise ValueError("Relevance grades must be 1, 2 or 3")
    modes = ["bm25", "lsa", "hybrid"] if engine.stats()["lsa_enabled"] else ["bm25"]
    if engine.stats()["sbert_enabled"]:
        modes.append("sbert")
    answerable_count = sum(bool(q["relevance"]) for q in queries)
    if not answerable_count:
        raise ValueError("At least one answerable query is required")
    output = {
        "matches_frozen_bytes": source_hash == qrels["metadata"]["corpus_sha256"],
        "evaluation_status": "preliminary, AI-authored source-reviewed judgements; not human-validated or blind",
        "python_version": platform.python_version(), "platform": platform.platform(),
        "corpus_file_sha256": source_hash,
        "qrels_sha256": hashlib.sha256(qrels_path.read_bytes()).hexdigest(),
        "dependency_import_ms": round(IMPORT_MS, 3), "index": engine.stats(),
        "k": k, "answerable_queries": answerable_count,
        "no_answer_queries": len(queries) - answerable_count,
        "metric_policy": "Macro means over answerable queries; relevance>=1. Fixed-k precision. MRR and MAP truncated at k. No-answer empty results reported separately.",
        "limitations": qrels["metadata"]["limitations"], "modes": {},
    }
    for mode in modes:
        details, latencies, scores, no_answers = [], [], [], []
        for query in queries:
            start = time.perf_counter()
            results = engine.search(query["query"], top_k=k, mode=mode)
            elapsed = (time.perf_counter() - start) * 1000
            ids = [row.article_id for row in results]
            measured = retrieval_metrics(ids, query["relevance"], k)
            latencies.append(elapsed)
            if query["relevance"]:
                scores.append(measured)
            else:
                no_answers.append(int(not ids))
            details.append({
                "query_id": query["id"], "query": query["query"],
                "answerable": bool(query["relevance"]), "metrics": measured,
                "latency_ms": round(elapsed, 3),
                "results": [{"article_id": row.article_id, "title": row.title,
                             "score": row.score, "grade": query["relevance"].get(row.article_id, 0)}
                            for row in results],
            })
        aggregate = {key: round(statistics.mean(item[key] for item in scores), 6) for key in scores[0]}
        aggregate[f"mrr@{k}"] = aggregate.pop(f"rr@{k}")
        aggregate[f"map@{k}"] = aggregate.pop(f"ap@{k}")
        aggregate["no_answer_empty_rate"] = statistics.mean(no_answers) if no_answers else None
        aggregate["median_query_ms"] = round(statistics.median(latencies), 3)
        aggregate["p95_query_ms"] = round(_percentile(latencies, 0.95), 3)
        output["modes"][mode] = {"aggregate": aggregate, "queries": details}
    if not engine.stats()["lsa_enabled"]:
        output["skipped_modes"] = {"lsa": engine.stats()["lsa_reason"], "hybrid": "Same BM25 fallback; no independent semantic score"}
    return output


def markdown_report(result: dict) -> str:
    k = result["k"]
    info = result["index"]
    rows = ["# Preliminary retrieval evaluation", "",
            "These scores use AI-authored, source-reviewed relevance judgements. They are not a human-labelled benchmark or a blind user study.", "",
            f"Corpus: {info['input_records']} input records, {info['articles']} indexed, {info['skipped_records']} invalid records skipped. "
            f"Queries: {result['answerable_queries']} answerable + {result['no_answer_queries']} no-answer. Regression set, also used during development.", "",
            f"| Mode | P@{k} | R@{k} | MRR@{k} | nDCG@{k} | MAP@{k} | Top-1 relevant | No-answer empty | median / p95 ms |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for mode, measured in result["modes"].items():
        a = measured["aggregate"]
        values = [a[f"precision@{k}"], a[f"recall@{k}"], a[f"mrr@{k}"], a[f"ndcg@{k}"], a[f"map@{k}"], a["top1_relevant"]]
        rows.append(f"| {mode} | " + " | ".join(f"{v:.3f}" for v in values)
                    + f" | {a['no_answer_empty_rate'] if a['no_answer_empty_rate'] is not None else 'n/a'} | {a['median_query_ms']} / {a['p95_query_ms']} |")
    rows.extend(["", f"Build: {info['build_ms']} ms after module import. Cold dependency/module import: {result['dependency_import_ms']} ms. "
                 "Query times include result snippets; timings are one local run, not a hardware-independent guarantee.", "",
                 "Precision divides by k even when fewer results are returned. Recall divides by all labelled relevant records. "
                 "MRR and MAP are truncated at k. nDCG uses graded gain 2^grade-1. Macro averages exclude the two no-answer queries. "
                 "Scores and similarity values are ranking signals, not probabilities.", "", "## Limits", ""])
    rows.extend(f"- {text}" for text in result["limitations"])
    rows.extend(["", "## Reproduction", "", "```bash", "python evaluate_search.py", "```", "",
                 f"Corpus SHA256: `{result['corpus_file_sha256']}`", "",
                 f"Qrels SHA256: `{result['qrels_sha256']}`", "",
                 "Full per-query returned IDs, titles, scores and relevance grades are in `results.json`. Review misses there rather than treating a single average as proof of semantic understanding.", ""])
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/news.json")
    parser.add_argument("--qrels", type=Path, default=ROOT / "evaluation/qrels.json")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation/results.json")
    parser.add_argument("--report", type=Path, default=ROOT / "evaluation/RESULTS.md")
    parser.add_argument("--no-lsa", action="store_true")
    args = parser.parse_args()
    try:
        result = evaluate(args.data, args.qrels, args.top, args.no_lsa)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Evaluation error: {exc}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(markdown_report(result), encoding="utf-8")
    print(json.dumps({mode: values["aggregate"] for mode, values in result["modes"].items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
