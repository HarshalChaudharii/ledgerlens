# ADR-0009: Hybrid retrieval with a pinned local embedding model, in-process BM25 and pgvector

- Status: Accepted (M4, 2026-12-18)
- Date: 2026-12-18

## Context

M4 (ROADMAP) needs contract retrieval for PRODUCT-SPEC §6.5:
- a contract and amendment corpus;
- clause chunking;
- BM25, dense embeddings in pgvector, and reciprocal rank fusion (RRF);
- Recall@k, MRR, nDCG, applicable-version@1 and latency, reported for each configuration.

**The user's decisions (2026-12-18):**
- Use **local FastEmbed**, and pin the model revision for reproducibility.
- Use the **real model for retrieval evaluations**, and deterministic fake embeddings **only in automated tests**.
- Compare BM25, dense and hybrid RRF in M4. **Defer** the OpenAI embedding comparison and reranking to **M6**.
- No paid calls.

## Decision

1. **Embedding model:** BAAI/bge-small-en-v1.5 (384 dimensions, MIT), as the ONNX export `Qdrant/bge-small-en-v1.5-onnx-Q`, run by `fastembed` 0.10.0 on `onnxruntime`. There is no PyTorch and no API key.
   - **Pinned** to Hugging Face commit `aa8f8b060edb00e03bfdd08813a2949946c8ba55`, with the SHA-256 of all 7 files in `ledgerlens/retrieval/embeddings.py`.
   - fastembed's own cache always follows the latest revision. So the pinned files are downloaded into a directory of their own (`~/.cache/ledgerlens/models/<repository>/<revision>`) and loaded from there with `specific_model_path`.
   - Every file is verified before loading.
   - A download happens only when asked (`--allow-download`).
2. **Tests:** `HashEmbedder`, a deterministic hashed bag of words, is used in tests only. Tests never download a model or call a network.
3. **BM25:** Okapi BM25 (k1 = 1.2, b = 0.75), written in Python over the stored chunk texts.
   - The corpus has a few hundred chunks.
   - PostgreSQL full-text `ts_rank` is not BM25: it has no IDF and no length normalisation.
   - No search engine dependency is added.
4. **Dense search:** chunk embeddings go in a pgvector `vector(384)` column (migration `0004`), with an **HNSW** index using cosine distance.
   - Queries order by `embedding <=> query`, with `hnsw.ef_search = 100`, so the 50 candidates handed to RRF can all be returned.
5. **Hybrid:** RRF with k = 60 over the top 50 of each ranking. It uses ranks only, so the two kinds of score never need a common scale.
6. **Chunking:** one chunk per clause, with the version's header line (contract, version, effective date) prefixed to every chunk.
7. **Evaluation:** the corpus is indexed inside one database transaction, which is rolled back, so the run leaves no rows behind.
   - The controller verifies all files before evaluation. The Python file audit then permits the two verified runtime files for input loading and the pinned model files for indexing and search.
   - Scoring uses the labels after the audit.
   - Two runs on the same Windows host gave a byte-identical `results.json`. Different hosts may order near-ties differently.
   - Latency depends on the machine, so it is written to its own file.

## Consequences

- **Reproducibility:** retrieval needs no paid service and runs offline after a one-time 66 MB download. Changing the model is a reviewed change of the pin.
- **Dependencies:** the main group gains `fastembed`, which pulls `onnxruntime`, `numpy`, `tokenizers` and `huggingface-hub`, and `pgvector` (the SQLAlchemy `Vector` type).
- **Measured finding** (`evaluations/results/2026-12-18-m4-retrieval-dev/`): text retrieval rarely picks the applicable version among near-identical restated versions (applicable-version@1 is 0.33–0.48). Choosing the version is a deterministic date rule (§6.5) over structured metadata, so M5 must apply it to all versions of the PO line's contract (§7). The top k may omit a version, and the latest effective date can have ties.
- **Deferred to M6:** a hosted embedding model, comparing models, rerankers, and HNSW parameter tuning.
