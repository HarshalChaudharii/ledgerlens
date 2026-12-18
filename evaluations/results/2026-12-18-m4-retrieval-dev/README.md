# M4 retrieval: BM25, dense and hybrid RRF (development)

- **What:** three retrieval configurations over the contract corpus of `dev-retrieval-v1` (fingerprint `fb9ebc36…237b`), scored on its 80 labelled queries (EVALUATION §5).
  - **Corpus:** 10 contracts, 31 restated versions and 219 clause chunks.
  - **Queries.** The set includes 48 price questions and 32 clause questions (payment, delivery, warranty, termination). Every query names a date. 16 dates fall on a version's effective date, 16 on the day before one, and 7 queries have two versions tied for the latest effective date. Three of those ask about a price that differs between the tied versions. The other four ask about identical non-price terms.
- **Configurations** ([ADR-0009](../../../docs/decisions/0009-hybrid-retrieval-local-embeddings.md)):
  - `bm25`: Okapi BM25 over the chunk texts;
  - `dense` uses BAAI/bge-small-en-v1.5 at pinned revision `aa8f8b06` with pgvector cosine search. An HNSW index is available. PostgreSQL chose a scan and sort for this small table in the Linux review.
  - `hybrid`: RRF (k = 60) over each ranking's top 50.
- **Cost:** no model API was called, and there were 0 paid calls. The embedding model runs locally.
- **Files:** `report.md` (every table and breakdown), `results.json` (metrics and the top-10 units per query and configuration), `latency.json`, `manifest.json` (commit, model, PostgreSQL 18.7, pgvector 0.8.7).
- **Repeatability.** Two Windows runs gave byte-identical results. Two Linux review runs also matched each other. Across hosts the lower ranks differed for `q-042` and `q-060`. Every top result and the overall quality scores agreed at the displayed precision. Timings varied by host.
- **Reproduce** (needs `pnpm run db:up`, `pnpm run db:migrate`, and the pinned model, fetched once with `--allow-download`):

```
cd backend
uv run python -m ledgerlens.evaluation.retrieval_eval \
  --dataset ../evaluations/datasets/retrieval/dev-retrieval-v1 \
  --out ../evaluations/results/2026-12-18-m4-retrieval-dev
```

The run indexes everything inside one transaction and rolls it back, so the database keeps no rows (verified: 0 contract rows afterwards).

## Results (all 80 queries)

| Metric | BM25 | Dense | Hybrid RRF |
|---|---|---|---|
| Recall@1 | 0.156 | 0.194 | **0.281** |
| Recall@5 | 0.550 | **0.694** | 0.650 |
| Recall@10 | 0.725 | **0.894** | 0.819 |
| MRR@10 | 0.325 | 0.432 | **0.451** |
| nDCG@10 | 0.473 | **0.645** | 0.615 |
| Applicable-version@1 | 0.388 | 0.325 | **0.475** |
| Contract@1 (diagnostic) | 0.875 | **0.938** | **0.938** |
| Latency P50 / P95 (ms) | 1.7 / 4.1 | 71.3 / 107.7 | 71.9 / 117.7 |

**Metric definitions:**
- Recall@k and MRR@10 count the grade-2 units: the queried clause in an applicable version. For a conflict query, both applicable versions are answers, so Recall@1 is at most 0.5.
- nDCG@10 uses the graded labels: 2 for the queried clause in an applicable version, 1 for the same clause in another version.
- Applicable-version@1 asks whether the top chunk is from the right contract and an applicable version, whatever its clause.

## Reading the results

- **Dense retrieval finds the right clause most reliably,** with the best Recall@10 and nDCG@10. Many queries name items by paraphrase ("safety helmets", "zip ties") rather than by the contract's wording, and that hurts BM25.
- **Hybrid puts the right answer first most often,** with the best Recall@1 and MRR@10. It doesn't beat dense on recall in the top 5 and top 10: RRF also promotes BM25's errors.
- **None of the three reliably picks the applicable version.** Every version restates the same clauses, so the right clause of a superseded version is almost as similar to the query as the right clause of the applicable one. The contract itself is usually right (contract@1 is 0.88–0.94).
- **BM25's version picks come from string matching, not date reasoning.** Its applicable-version@1 is 1.00 when the query date equals a version's effective date, because that date string appears in the version's header. It is 0.00 on the day before an effective date.
- **What this means for M5.** For the PO line's contract, use the complete version metadata and keep every version tied for the latest effective date on or before the order date (§6.5). For example, hybrid misses C-03/A1 entirely in its top 10 for `q-006`. Check the item price in each applicable text and abstain on disagreement or missing evidence (§7).

| Applicable-version@1 by date position | BM25 | Dense | Hybrid |
|---|---|---|---|
| On an effective date (16) | 1.00 | 0.19 | 1.00 |
| Day before an effective date (16) | 0.00 | 0.31 | 0.19 |
| Inside a version's span (48) | 0.31 | 0.38 | 0.40 |

- **Clause questions are harder than price questions** for every configuration, for example nDCG@10 of 0.23–0.27 for payment terms against 0.65–0.82 for prices. The question wording ("how many days do we have to pay") shares few words with the clause ("the buyer pays within 45 days"). `report.md` has each query type.
- **Latency:** BM25 runs in memory in about 2 ms. Dense and hybrid time is mostly embedding the query with the CPU ONNX model on one thread; the pgvector query itself is a small part. These figures come from one Windows development machine and are indicative only.

## Limits

- **Scale:** 80 synthetic queries over 219 chunks, one development run, no confidence intervals (those come in M6).
- **Template and date bias.** The 80 rows contain 74 distinct question texts. Reported means weight all rows equally. All on-date queries use C-01 and C-06. All day-before queries use C-03 and C-08. The two groups compare different contracts, so their rates alone cannot isolate the effect of the date.
- **Authorship:** the generator writes the corpus, the queries and the labels, so labels are exact by construction. A sample of 8 was checked by hand against the §6.5 rule.
- **Deferred to M6:** comparing embedding models (including a hosted one), a cross-encoder reranker, and HNSW parameter tuning.
