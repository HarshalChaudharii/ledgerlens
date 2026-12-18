# 06 · Hybrid retrieval (M4)

How LedgerLens finds contract clauses: lexical BM25, dense embeddings in pgvector, and their fusion. It also covers how the three are measured ([ADR-0009](../decisions/0009-hybrid-retrieval-local-embeddings.md); results in `evaluations/results/2026-12-18-m4-retrieval-dev/`).

---

## 1. BM25: lexical relevance

**Status:** Implemented (M4).

**What:** a scoring function for "how well does this text match these query words". For each query term it adds:
- **idf**, which is larger for rare words;
- **saturating term frequency**: the second occurrence of a word adds less than the first;
- **length normalisation**: long chunks don't win just by being long.

score = Σ idf(t) · f(t,d)(k1+1) / (f(t,d) + k1(1 − b + b·|d|/avgdl)), with k1 = 1.2 and b = 0.75.

**Why:** BM25 is exact on identifiers. An item code like `TNR-07` or a date string is matched precisely, where an embedding may blur it.

**In LedgerLens:**
- `ledgerlens/retrieval/bm25.py` stores per-chunk word counts in memory and scores every chunk for each query.
- Hyphenated tokens are kept whole and also split.
- PostgreSQL's `ts_rank` was not used: it has no IDF and is not BM25.

**Node analogy:** what Elasticsearch or OpenSearch do by default (their default similarity is BM25); here it is about 60 lines of code.

**Limitation, measured:** BM25 fails on paraphrase ("safety helmets" against "hard hat"). It can also look right for the wrong reason: it picks the right contract version when the query's date string happens to appear in that version's header.

## 2. Dense embeddings and model pinning

**Status:** Implemented (M4).

**What:** a model maps text to a vector (384 numbers for bge-small), so that similar meanings get nearby vectors. Relevance is then cosine similarity.

**Why:** it handles synonyms and paraphrase, which BM25 misses.

**In LedgerLens:**
- `ledgerlens/retrieval/embeddings.py` runs BAAI/bge-small-en-v1.5 through fastembed (ONNX, CPU, no API).
- The model is pinned to one Hugging Face commit, and every file's SHA-256 is checked before loading, so repeat runs use the same inputs. Small numerical differences across hosts can reorder close scores.
- Tests use `HashEmbedder`, a deterministic stand-in, so they never download anything.

**Node analogy:** pinning a model like a lockfile entry with an integrity hash (`package-lock.json`'s `integrity` field).

**Limitations:** a small general-purpose model knows little about domain wording. Changing the model invalidates every stored vector, which is why each chunk records its `embedding_model`.

## 3. Vector search in PostgreSQL: pgvector and HNSW

**Status:** Implemented (M4).

**What:**
- **pgvector** adds a `vector(n)` column type and distance operators to PostgreSQL. `<=>` is cosine distance.
- **HNSW** is an approximate nearest-neighbour index: a layered graph that answers "the closest vectors" without comparing against every row.

**Why:** the vectors live next to the relational data, in one database and one transaction, with no separate vector store.

**In LedgerLens:**
- Migration `0004` creates `contract_chunk.embedding vector(384)` with an HNSW `vector_cosine_ops` index.
- `Retriever.dense` orders by cosine distance, with `hnsw.ef_search = 100`. ef_search must be at least the number of results wanted, or HNSW may return fewer.
- A test checks the pgvector order against exact cosine similarity.

**Node analogy:** the same as using pgvector from Prisma or Knex with raw SQL; SQLAlchemy has a `Vector` type and `.cosine_distance()`.

**Limitations:** HNSW is approximate. PostgreSQL may choose an exact scan and sort for small tables. Check the query plan before attributing speed or recall to HNSW.

## 4. Hybrid retrieval with reciprocal rank fusion (RRF)

**Status:** Implemented (M4).

**What:** combine several rankings by rank, not by score: each document gets Σ 1/(k + rank), with k = 60.

**Why:** BM25 scores and cosine similarities sit on incomparable scales. RRF needs no calibration, and it rewards documents that both methods rank well.

**In LedgerLens:** `ledgerlens/retrieval/hybrid.py` fuses the top 50 of BM25 and of dense search.

**Measured:**
- Hybrid had the best Recall@1, MRR@10 and applicable-version@1.
- Dense alone had the best Recall@10 and nDCG@10, because RRF also promotes BM25's errors.
- So "hybrid is better" depends on the metric that matters to the consumer of the results.

## 5. Ranking metrics: Recall@k, MRR, nDCG

**Status:** Implemented (M4).

**What:**
- **Recall@k:** the share of the answers found in the top k.
- **MRR:** the reciprocal rank of the first answer, so 1 for first place and ½ for second.
- **nDCG:** graded gains (2^grade − 1), discounted by log₂(rank + 1), divided by the best possible ordering's score.

**Why:** they answer different questions:
- Recall@k: is the answer anywhere the agent will look?
- MRR: is it first?
- nDCG: is the whole list well ordered, including partially relevant items?

**In LedgerLens:**
- `ledgerlens/evaluation/retrieval_eval.py` implements them.
- Labels are graded: 2 for the queried clause in an applicable version, 1 for the same clause in another version.
- **applicable-version@1** is a domain metric: is the top result from the version that legally applies?

**Limitation:** with two equally correct answers (a conflict), Recall@1 can be at most 0.5. Read it per query group, not only as a mean.

## 6. Chunking, and the limits of similarity for versioned documents

**Status:** Implemented (M4); the version-selection follow-up is planned for M5.

**What:**
- **Chunking** decides the unit of retrieval. Here one chunk is one contract clause, with the version header prefixed.
- **Versioned documents** contain the same clause many times in near-identical form.

**Why:**
- A clause-sized chunk answers one question.
- The header lets a chunk retrieved on its own say which contract and version it belongs to.
- Labels refer to (contract, version, clause), so they don't depend on the chunker.

**Measured lesson:** retrieval found the right contract 88–94% of the time, but the applicable version only 33–48% of the time. "Which version applies on this date?" is a rule over structured metadata (PRODUCT-SPEC §6.5), not a similarity question, so code should answer it after retrieval.

**Node analogy.** For the PO line's contract, find the maximum effective date on or before the order date and fetch all versions with that date. Using `LIMIT 1` could hide a conflicting amendment. Compare the cited prices for this item in every tied version and abstain if any price is missing or they disagree.

**Self-check:** why does BM25 score 1.0 on applicable-version@1 for queries dated exactly on an effective date, but 0.0 for the day before? What does that tell you about trusting an aggregate metric?
