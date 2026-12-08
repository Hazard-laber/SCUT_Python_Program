# Member 3: Information Indexing and Retrieval

## Scope and interfaces

The team's allocation assigns member 3 keyword retrieval, indexing, semantic retrieval, relevance ranking and evaluation. This implementation consumes member 2's existing data. It provides `SearchEngine`, `SearchResult`, `get_engine`, `search`, and `DATABASE_FILE` using the interface required by the existing Flask application. The implementation was written independently without reading the previous search implementation referenced in the repository history.

The search module reads a JSON array or the SQLite `news` table without modifying the source. It maps JSON `id` to `article_id`, preserves original URLs, and returns title, publication date, summary, query-centred snippet, highlight terms and ranking scores. Invalid records and duplicate URLs are reported. The supplied raw corpus has 120 records, of which 119 have usable bodies. The one empty-body video record is excluded. The upstream database snapshot has only 50 records, so an optional bridge creates a separate 119-record demonstration database.

## Text processing and indexing

HTML tags, scripts, style contents, entities, zero-width characters and literal escaped newlines are handled before indexing. Queries and documents share case normalization, English tokenization, stopword removal and conservative plural normalization. This is deliberately not a complete linguistic lemmatizer.

An in-memory inverted index maps terms to document identifiers and frequencies. Each title occurrence contributes three term-frequency units and each body occurrence one. Document lengths use the same weighting. For N documents and document frequency df, the index stores:

`idf(t) = log(1 + (N - df(t) + 0.5) / (df(t) + 0.5))`

The BM25 contribution is:

`idf(t) * tf(t,d) * (k1 + 1) / [tf(t,d) + k1 * (1 - b + b * dl(d)/avgdl)]`

Here `k1=1.5` and `b=0.75`. Unique normalized query terms contribute once each. Ties are broken by newer date and then article ID. This gives deterministic ordering without an undisclosed recency boost.

## Latent semantic analysis

TF-IDF uses unigram and bigram features, sublinear term frequency and L2 normalization. Normalized tokens are reused from indexing to avoid repeated corpus tokenization. The retained dimension count is at most 48 and is bounded by the document and feature counts.

For up to 500 documents, the implementation calculates an exact thin SVD through the small document Gram matrix. If `X X^T = U S^2 U^T`, then the feature-space right singular vectors are `V = X^T U / S`. Numerically zero singular values are discarded. Documents and queries both project through V and are L2-normalized; cosine similarity is calculated in this shared latent space. For larger corpora the implementation switches to scikit-learn's randomized `TruncatedSVD`, with a fixed random seed.

LSA captures statistical co-occurrence. It is not a deep language model and does not guarantee paraphrase understanding. A cosine below 0.15 is suppressed to reduce weak projection noise. With missing optional dependencies or insufficient usable dimensions, the module transparently falls back to BM25 and reports this in `stats()`.

## Hybrid ranking

`hybrid(d,q) = 0.7 * BM25(d,q)/max_d BM25(d,q) + 0.3 * accepted_LSA_cosine(d,q)`

The lexical component is zero when no document has a positive BM25 score. Returned component scores remain available for inspection. These values are ranking signals, not calibrated probabilities. The default weights follow the existing frontend's interface description; they were not fitted to the preliminary relevance labels.

## Robustness and integration

A process-wide singleton avoids indexing in every HTTP request. Searches use a complete snapshot. `reload()` builds a replacement before publishing it; failed rebuilds retain the previous index. SQLite connections are read-only, missing databases do not get silently created, and source-change metadata includes the WAL file. Text snippets contain plain text so the existing frontend can escape and highlight them. Optional inclusive date filters are available without changing the original positional method signature.

The independent data bridge uses a temporary transactional database and atomic publication. It refuses to overwrite existing output unless requested. The web validation tool uses the unchanged team's Flask application through its test client.

## Evaluation and evidence

The frozen preliminary evaluation contains 24 queries, including two with no relevant corpus records. A separate AI subtask reviewed available source text and authored graded relevance judgements before seeing the search implementation or rankings. Evaluation reports fixed-k precision, record-level recall, truncated reciprocal rank and average precision, graded nDCG, and no-answer empty-result behaviour. Formula tests verify denominators and graded gains. The report includes corpus and qrels hashes and per-query returned IDs.

The labels are AI-authored and have not been validated by a human panel. Queries were inspired by the corpus, so the set is not a blind user evaluation. Record-level duplicates are separately labelled. An unrelated query can still retrieve articles sharing broad terms: this program retrieves news and does not decide whether the corpus can factually answer a question. See `evaluation/RESULTS.md` for the actual scores and limitations, and `docs/VALIDATION.md` for functional validation.

## Development provenance and report use

Source code and preliminary relevance labels in this package were produced with Codex assistance. A student's report should describe their actual review, modifications, execution and understanding, and acknowledge development assistance accurately. This document describes the delivered implementation; it does not claim that a particular student independently wrote or verified every line.

The dataset is reused from the team's member-2 crawler; its collection is not part of member 3's contribution. Existing web templates and crawler source are not redistributed in this code package. See `data/PROVENANCE.json` for the fixed source snapshot and content hash.
