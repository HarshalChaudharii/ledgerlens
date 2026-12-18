# M4 retrieval: BM25, dense and hybrid RRF

- Dataset `dev-retrieval-v1`, fingerprint `fb9ebc36d5875117fcaf59b90f5aa357ec66d267c7bc7b7da308944193a2237b`.
- Embedder `BAAI/bge-small-en-v1.5@aa8f8b060edb`. Corpus: 31 versions, 219 clause chunks, 80 queries.
- Leakage audit: 0 files opened during retrieval, none on the scorer side.

## all (80 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.156 | 0.194 | 0.281 |
| recall@5 | 0.550 | 0.694 | 0.650 |
| recall@10 | 0.725 | 0.894 | 0.819 |
| mrr@10 | 0.325 | 0.432 | 0.451 |
| ndcg@10 | 0.473 | 0.645 | 0.615 |
| applicable_version@1 | 0.388 | 0.325 | 0.475 |
| contract@1 | 0.875 | 0.938 | 0.938 |

## type=price (48 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.219 | 0.302 | 0.385 |
| recall@5 | 0.771 | 0.938 | 0.896 |
| recall@10 | 0.938 | 1.000 | 0.979 |
| mrr@10 | 0.449 | 0.580 | 0.605 |
| ndcg@10 | 0.654 | 0.820 | 0.800 |
| applicable_version@1 | 0.354 | 0.312 | 0.417 |
| contract@1 | 0.938 | 0.958 | 0.958 |

## type=payment terms (12 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.083 | 0.000 | 0.083 |
| recall@5 | 0.250 | 0.167 | 0.167 |
| recall@10 | 0.417 | 0.500 | 0.500 |
| mrr@10 | 0.141 | 0.104 | 0.150 |
| ndcg@10 | 0.231 | 0.232 | 0.274 |
| applicable_version@1 | 0.500 | 0.333 | 0.500 |
| contract@1 | 0.750 | 1.000 | 0.917 |

## type=delivery (10 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.000 | 0.050 | 0.100 |
| recall@5 | 0.200 | 0.400 | 0.400 |
| recall@10 | 0.300 | 0.800 | 0.500 |
| mrr@10 | 0.100 | 0.245 | 0.201 |
| ndcg@10 | 0.135 | 0.427 | 0.317 |
| applicable_version@1 | 0.400 | 0.500 | 0.600 |
| contract@1 | 0.900 | 0.800 | 0.900 |

## type=warranty (5 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.200 | 0.100 | 0.200 |
| recall@5 | 0.200 | 0.300 | 0.200 |
| recall@10 | 0.400 | 0.900 | 0.500 |
| mrr@10 | 0.222 | 0.369 | 0.247 |
| ndcg@10 | 0.237 | 0.488 | 0.328 |
| applicable_version@1 | 0.400 | 0.200 | 0.600 |
| contract@1 | 0.800 | 1.000 | 0.800 |

## type=termination and governing law (5 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.000 | 0.000 | 0.200 |
| recall@5 | 0.200 | 0.600 | 0.400 |
| recall@10 | 0.600 | 1.000 | 1.000 |
| mrr@10 | 0.129 | 0.239 | 0.395 |
| ndcg@10 | 0.215 | 0.543 | 0.537 |
| applicable_version@1 | 0.400 | 0.200 | 0.600 |
| contract@1 | 0.600 | 0.800 | 1.000 |

## boundary=day_before (16 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.000 | 0.188 | 0.125 |
| recall@5 | 0.438 | 0.750 | 0.438 |
| recall@10 | 0.562 | 0.875 | 0.625 |
| mrr@10 | 0.151 | 0.366 | 0.271 |
| ndcg@10 | 0.398 | 0.633 | 0.511 |
| applicable_version@1 | 0.000 | 0.312 | 0.188 |
| contract@1 | 1.000 | 1.000 | 1.000 |

## boundary=inside (48 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.094 | 0.240 | 0.177 |
| recall@5 | 0.438 | 0.677 | 0.625 |
| recall@10 | 0.688 | 0.885 | 0.823 |
| mrr@10 | 0.261 | 0.481 | 0.384 |
| ndcg@10 | 0.439 | 0.663 | 0.584 |
| applicable_version@1 | 0.312 | 0.375 | 0.396 |
| contract@1 | 0.792 | 0.958 | 0.896 |

## boundary=on_effective_date (16 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.500 | 0.062 | 0.750 |
| recall@5 | 1.000 | 0.688 | 0.938 |
| recall@10 | 1.000 | 0.938 | 1.000 |
| mrr@10 | 0.692 | 0.352 | 0.832 |
| ndcg@10 | 0.648 | 0.601 | 0.811 |
| applicable_version@1 | 1.000 | 0.188 | 1.000 |
| contract@1 | 1.000 | 0.812 | 1.000 |

## conflict (7 queries)

| Metric | bm25 | dense | hybrid |
|---|---|---|---|
| recall@1 | 0.071 | 0.214 | 0.071 |
| recall@5 | 0.286 | 0.643 | 0.571 |
| recall@10 | 0.571 | 0.786 | 0.786 |
| mrr@10 | 0.259 | 0.589 | 0.343 |
| ndcg@10 | 0.371 | 0.667 | 0.532 |
| applicable_version@1 | 0.429 | 0.571 | 0.429 |
| contract@1 | 0.714 | 1.000 | 0.714 |

## Latency per query (ms)

| | bm25 | dense | hybrid |
|---|---|---|---|
| p50 | 1.7 | 71.34 | 71.91 |
| p95 | 4.05 | 107.74 | 117.72 |
