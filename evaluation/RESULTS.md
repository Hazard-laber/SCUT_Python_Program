# Preliminary retrieval evaluation

These scores use AI-authored, source-reviewed relevance judgements. They are not a human-labelled benchmark or a blind user study.

Corpus: 120 input records, 119 indexed, 1 invalid records skipped. Queries: 22 answerable + 2 no-answer. No tuning was performed against these qrels.

| Mode | P@5 | R@5 | MRR@5 | nDCG@5 | MAP@5 | Top-1 relevant | No-answer empty | median / p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| bm25 | 0.418 | 0.888 | 1.000 | 0.935 | 0.847 | 1.000 | 0 | 5.261 / 19.755 |
| lsa | 0.436 | 0.898 | 1.000 | 0.950 | 0.878 | 1.000 | 0 | 9.95 / 27.007 |
| hybrid | 0.418 | 0.882 | 1.000 | 0.947 | 0.865 | 1.000 | 0 | 9.127 / 17.387 |

Build: 577.257 ms after module import. Cold dependency/module import: 8099.371 ms. Query times include result snippets; timings are one local run, not a hardware-independent guarantee.

Precision divides by k even when fewer results are returned. Recall divides by all labelled relevant records. MRR and MAP are truncated at k. nDCG uses graded gain 2^grade-1. Macro averages exclude the two no-answer queries. Scores and similarity values are ranking signals, not probabilities.

## Limits

- These are AI-authored preliminary source-based judgements, not a human-labelled benchmark, human user study or independently verified factual assessment of the source news.
- Queries were written after reading the corpus, so the set measures performance on this fixed corpus and is not a blind sample of real user queries.
- No second assessor or inter-annotator agreement is available; ambiguous grades should be reviewed by teammates before using results in the final report.
- The set contains 22 answerable and 2 no-answer English queries and cannot establish general semantic understanding, bilingual quality or performance on future news.
- The source includes related or near-duplicate stories at separate URLs. All relevant record IDs are labelled, which can make record-level recall lower when returning one result per story.
- One corpus record has an empty body; judgements use only available title and body and do not crawl or verify external pages.

## Reproduction

```bash
python evaluate_search.py
```

Corpus SHA256: `e0f089d6b58c14dc5ff75d4e8b41ca0dfc3eb0ecf2945a93cded4742bc4766ce`

Qrels SHA256: `e8586eb6a65d976c866561eb6f4c7e53084b118f0d2eb8f07296be0c7cf9bf33`

Full per-query returned IDs, titles, scores and relevance grades are in `results.json`
(generated on demand by `python evaluate_search.py`; the file itself is git-ignored to keep the
repository small). Review misses there rather than treating a single average as proof of semantic understanding.
