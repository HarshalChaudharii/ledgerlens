"""Retrieval evaluation (M4; EVALUATION §5 "Retrieval"): BM25, dense and hybrid RRF.

Procedure:
1. **Verify the dataset**: ``dev-retrieval-v1`` must rebuild byte for byte from its generator.
2. **Index**: every contract version is chunked by clause and embedded with the given embedder,
   inside one database transaction that the command line rolls back afterwards.
3. **Retrieve** (the runtime phase): each query's text, and nothing else, goes to each
   configuration. After verification, the audit permits the two runtime inputs for loading
   and verified model files for indexing and search. Scoring follows the audit.
4. **Score** (graded labels: 2 = the queried clause in an applicable version, 1 = the same
   clause in another version of the contract):
   - Recall@k (k = 1, 5, 10): share of the grade-2 units found in the top k;
   - MRR@10: reciprocal rank of the first grade-2 unit;
   - nDCG@10 with gain 2^grade - 1;
   - applicable-version@1: the top chunk is from the right contract and an applicable version
     (any clause); contract@1 (the right contract) is reported beside it as a diagnostic;
   - latency per query (P50/P95, milliseconds; machine-dependent, so kept in its own file).

The real pinned model is used for evaluation (ADR-0009); tests use ``HashEmbedder``.

    python -m ledgerlens.evaluation.retrieval_eval --dataset DIR --out DIR
"""

import argparse
import json
import math
import platform
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ledgerlens.db.engine import make_engine
from ledgerlens.db.models import ContractVersion
from ledgerlens.evaluation.harness import _git_state, _json_file, percentile
from ledgerlens.evaluation.leakage import record_opened_files
from ledgerlens.retrieval.embeddings import Embedder, FastEmbedEmbedder
from ledgerlens.retrieval.store import CONFIGS, ContractRecord, Hit, Retriever, index_contracts
from ledgerlens.synthetic import contracts
from ledgerlens.synthetic.dataset import sha256_hex

TOP_K = 10
RECALL_AT = (1, 5, 10)


class LeakageError(Exception):
    """Retrieval opened a scorer-side file."""


def load_runtime(dataset: Path) -> tuple[list[ContractRecord], list[dict[str, str]]]:
    corpus = json.loads((dataset / "corpus" / "contracts.json").read_text(encoding="utf-8"))
    queries = json.loads((dataset / "queries.json").read_text(encoding="utf-8"))
    if any(set(q) != {"id", "text"} for q in queries):
        raise ValueError("runtime queries may carry only an id and a text")
    records = [
        ContractRecord(
            contract_id=c["contract_id"],
            supplier_name=c["supplier_name"],
            version=c["version"],
            effective_from=date.fromisoformat(c["effective_from"]),
            signed_date=date.fromisoformat(c["signed_date"]),
            text=c["text"],
        )
        for c in corpus
    ]
    return records, queries


def unit(hit: Hit) -> str:
    return contracts.unit_id(hit.contract_id, hit.version, hit.clause)


def retrieve_all(
    retriever: Retriever, queries: Sequence[dict[str, str]]
) -> tuple[dict[str, dict[str, list[Hit]]], dict[str, dict[str, float]], list[str]]:
    """Top-k hits and latency (ms) per configuration and query, and the files opened."""
    hits: dict[str, dict[str, list[Hit]]] = {c: {} for c in CONFIGS}
    latency: dict[str, dict[str, float]] = {c: {} for c in CONFIGS}
    with record_opened_files() as opened:
        for query in queries:
            for config in CONFIGS:
                start = time.perf_counter()
                hits[config][query["id"]] = retriever.search(config, query["text"], TOP_K)
                latency[config][query["id"]] = (time.perf_counter() - start) * 1000
    return hits, latency, list(opened)


def _dcg(grades: Sequence[int]) -> float:
    return float(sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades)))


def score_query(
    ranked_units: Sequence[str], grades: dict[str, int], meta: dict[str, Any]
) -> dict[str, float]:
    answers = {u for u, g in grades.items() if g == 2}
    result: dict[str, float] = {}
    for k in RECALL_AT:
        result[f"recall@{k}"] = len(answers & set(ranked_units[:k])) / len(answers)
    first = next((i for i, u in enumerate(ranked_units[:TOP_K], 1) if u in answers), None)
    result["mrr@10"] = 0.0 if first is None else 1.0 / first
    ideal = _dcg(sorted(grades.values(), reverse=True)[:TOP_K])
    result["ndcg@10"] = _dcg([grades.get(u, 0) for u in ranked_units[:TOP_K]]) / ideal
    top = ranked_units[0].split("/") if ranked_units else ["", "", ""]
    right_contract = top[0] == meta["contract_id"]
    result["contract@1"] = float(right_contract)
    result["applicable_version@1"] = float(right_contract and top[1] in meta["applicable_versions"])
    return result


def _mean(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    keys = rows[0].keys()
    return {k: round(sum(r[k] for r in rows) / len(rows), 4) for k in keys}


def summarise(
    per_query: Mapping[str, dict[str, dict[str, float]]], meta: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    ids = sorted(meta)
    groups: dict[str, list[str]] = {"all": ids}
    for field in ("type", "boundary"):
        for qid in ids:
            groups.setdefault(f"{field}={meta[qid][field]}", []).append(qid)
    groups["conflict"] = [q for q in ids if len(meta[q]["applicable_versions"]) > 1]
    return {
        config: {
            name: {"queries": len(members), **_mean([per_query[config][q] for q in members])}
            for name, members in groups.items()
            if members
        }
        for config in per_query
    }


def _audit(opened: list[str], allowed: frozenset[Path]) -> None:
    """Check Python file opens against exact paths, including files outside this dataset."""
    unexpected = sorted({p for p in opened if Path(p).resolve() not in allowed})
    if unexpected:
        raise LeakageError(f"retrieval opened scorer-side or unexpected files: {unexpected[:5]}")


def evaluate(dataset: Path, session: Session, embedder: Embedder) -> dict[str, Any]:
    problems = contracts.check(dataset)
    if problems:
        raise ValueError(f"the retrieval dataset does not rebuild: {problems[:5]}")
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    root = dataset.resolve()
    with record_opened_files() as inputs:
        records, queries = load_runtime(dataset)
    _audit(inputs, frozenset({root / "corpus" / "contracts.json", root / "queries.json"}))

    if session.scalar(
        select(func.count())
        .select_from(ContractVersion)
        .where(ContractVersion.workspace_id.is_(None))  # demo workspaces are never read
    ):
        raise ValueError("the database already holds contract versions: refusing to mix them")
    allowed = embedder.verified_files if isinstance(embedder, FastEmbedEmbedder) else frozenset()
    with record_opened_files() as indexing:
        chunk_count = index_contracts(session, records, embedder)
        retriever = Retriever(session, embedder)
    _audit(indexing, allowed)

    hits, latency, opened = retrieve_all(retriever, queries)
    _audit(opened, allowed)

    labels = json.loads((dataset / "labels" / "qrels.json").read_text(encoding="utf-8"))
    meta = {
        m["id"]: m
        for m in json.loads((dataset / "labels" / "queries.json").read_text(encoding="utf-8"))
    }
    ranked = {c: {q: [unit(h) for h in hits[c][q]] for q in hits[c]} for c in CONFIGS}
    per_query: dict[str, dict[str, dict[str, float]]] = {
        c: {q: score_query(ranked[c][q], labels[q], meta[q]) for q in ranked[c]} for c in CONFIGS
    }
    return {
        "dataset": {"name": manifest["name"], "fingerprint": manifest["fingerprint"]},
        "embedder": embedder.name,
        "corpus": {"versions": len(records), "chunks": chunk_count, "queries": len(queries)},
        "leakage": {"files_opened_during_retrieval": len(opened), "scorer_side_opened": []},
        "summary": summarise(per_query, meta),
        "rankings": ranked,
        "per_query": per_query,
        "latency_ms": {
            c: {
                "p50": round(percentile(list(latency[c].values()), 50) or 0.0, 2),
                "p95": round(percentile(list(latency[c].values()), 95) or 0.0, 2),
            }
            for c in CONFIGS
        },
    }


def to_markdown(result: dict[str, Any]) -> str:
    metrics = ["recall@1", "recall@5", "recall@10", "mrr@10", "ndcg@10"]
    metrics += ["applicable_version@1", "contract@1"]
    out = [
        "# M4 retrieval: BM25, dense and hybrid RRF",
        "",
        f"- Dataset `{result['dataset']['name']}`, fingerprint "
        f"`{result['dataset']['fingerprint']}`.",
        f"- Embedder `{result['embedder']}`. Corpus: {result['corpus']['versions']} versions, "
        f"{result['corpus']['chunks']} clause chunks, {result['corpus']['queries']} queries.",
        f"- Leakage audit: {result['leakage']['files_opened_during_retrieval']} files opened "
        "during retrieval, none on the scorer side.",
        "",
    ]
    groups = list(result["summary"][CONFIGS[0]])
    for group in groups:
        n = result["summary"][CONFIGS[0]][group]["queries"]
        out += [f"## {group} ({n} queries)", ""]
        out.append("| Metric | " + " | ".join(CONFIGS) + " |")
        out.append("|---|" + "---|" * len(CONFIGS))
        for m in metrics:
            values = [f"{result['summary'][c][group][m]:.3f}" for c in CONFIGS]
            out.append(f"| {m} | " + " | ".join(values) + " |")
        out.append("")
    out += [
        "## Latency per query (ms)",
        "",
        "| | " + " | ".join(CONFIGS) + " |",
        "|---|---|---|---|",
    ]
    for p in ("p50", "p95"):
        out.append(
            f"| {p} | " + " | ".join(str(result["latency_ms"][c][p]) for c in CONFIGS) + " |"
        )
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.retrieval_eval")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-download", action="store_true", help="fetch the pinned model")
    args = parser.parse_args(argv)
    git = _git_state(Path.cwd())
    embedder = FastEmbedEmbedder(allow_download=args.allow_download)
    engine = make_engine()
    with engine.connect() as connection:
        outer = connection.begin()  # rolled back: the evaluation leaves no rows behind
        try:
            with Session(bind=connection) as session:
                server = session.scalar(text("SHOW server_version"))
                vector = session.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                )
                result = evaluate(args.dataset, session, embedder)
        except LeakageError as error:
            print(f"invalid_leakage: {error}", file=sys.stderr)
            return 4
        finally:
            outer.rollback()
    latency = result.pop("latency_ms")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_bytes(_json_file(result))
    (args.out / "latency.json").write_bytes(_json_file(latency))
    (args.out / "report.md").write_bytes(to_markdown({**result, "latency_ms": latency}).encode())
    (args.out / "manifest.json").write_bytes(
        _json_file(
            {
                "experiment": "m4-retrieval",
                "dataset": result["dataset"],
                "embedder": result["embedder"],
                "results_sha256": sha256_hex((args.out / "results.json").read_bytes()),
                "postgres": server,
                "pgvector": vector,
                "python": platform.python_version(),
                "machine": platform.platform(),
                "paid_calls": 0,
                **git,
            }
        )
    )
    print(to_markdown({**result, "latency_ms": latency}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
