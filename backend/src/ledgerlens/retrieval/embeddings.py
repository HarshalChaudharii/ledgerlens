"""Text embeddings for dense retrieval (M4, ADR-0009).

Two embedders share one interface:

- ``FastEmbedEmbedder``: BAAI/bge-small-en-v1.5 (384 dimensions), the ONNX export
  ``Qdrant/bge-small-en-v1.5-onnx-Q`` run locally by fastembed. No API key and no paid calls. The
  model is **pinned**: one Hugging Face commit, and the SHA-256 of every file is checked before
  it is loaded. fastembed's own cache follows the latest revision, so the pinned files live in a
  directory of their own and are loaded from there. Used for every retrieval evaluation.
- ``HashEmbedder``: deterministic bag-of-words hashing, for automated tests only. It needs no
  model and no network, and similar texts get similar vectors, so tests exercise real ranking.

Vectors are lists of floats: they are similarity features, never money (money stays Decimal).
"""

import hashlib
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

DIMENSIONS = 384


class Embedder(Protocol):
    name: str
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class PinnedModel:
    name: str  # fastembed's model name
    repository: str  # Hugging Face repository of the ONNX export
    revision: str  # Hugging Face commit
    files: dict[str, str]  # file name -> SHA-256

    def directory(self, cache_root: Path) -> Path:
        return cache_root / self.repository.replace("/", "--") / self.revision


BGE_SMALL = PinnedModel(
    name="BAAI/bge-small-en-v1.5",
    repository="Qdrant/bge-small-en-v1.5-onnx-Q",
    revision="aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    files={
        "config.json": "13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd",
        "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
        "ort_config.json": "99881c45e073696289224931dd48694398bc6bcd1fe7cb7018bca1e0cc00e1fc",
        "special_tokens_map.json": (
            "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a"
        ),
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        "tokenizer_config.json": (
            "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53"
        ),
        "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
    },
)
DEFAULT_CACHE = Path.home() / ".cache" / "ledgerlens" / "models"


class ModelIntegrityError(Exception):
    """A pinned model file is missing or its bytes differ from the pin."""


def verify_model(model: PinnedModel, directory: Path) -> None:
    for name, expected in model.files.items():
        path = directory / name
        if not path.is_file():
            raise ModelIntegrityError(f"{model.name}: missing {name} in {directory}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ModelIntegrityError(f"{model.name}: {name} does not match its pinned SHA-256")


def fetch_model(model: PinnedModel, cache_root: Path = DEFAULT_CACHE) -> Path:
    """Download exactly the pinned revision (only when missing), then verify every file."""
    directory = model.directory(cache_root)
    if not all((directory / name).is_file() for name in model.files):
        from huggingface_hub import snapshot_download

        snapshot_download(
            model.repository,
            revision=model.revision,
            local_dir=directory,
            allow_patterns=list(model.files),
        )
    verify_model(model, directory)
    return directory


class FastEmbedEmbedder:
    """The pinned local model. Construction verifies the files; it never follows a newer one."""

    def __init__(
        self,
        model: PinnedModel = BGE_SMALL,
        *,
        cache_root: Path = DEFAULT_CACHE,
        allow_download: bool = False,
    ) -> None:
        from fastembed import TextEmbedding

        directory = model.directory(cache_root)
        if allow_download:
            fetch_model(model, cache_root)
        else:
            verify_model(model, directory)
        # FastEmbed can reopen its verified config on the first batch.
        self.verified_files = frozenset(directory.resolve() / name for name in model.files)
        self.name = f"{model.name}@{model.revision[:12]}"
        self.dimensions = DIMENSIONS
        self._model: Any = TextEmbedding(model.name, specific_model_path=str(directory), threads=1)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.passage_embed(list(texts))]

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.query_embed(list(texts))]


_TOKEN = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """Tests, and the demo's fallback when the pinned model is not cached (it is never
    downloaded there): each lowercased word is hashed into one of ``dimensions`` buckets, and the
    count vector is L2-normalised. Deterministic across processes and platforms. Its "dense"
    ranking is only a bag of words; BM25 is unaffected."""

    name = "hash-bow-test"

    def __init__(self, dimensions: int = DIMENSIONS) -> None:
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in _TOKEN.findall(text.lower()):
            bucket = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
            vector[bucket % self.dimensions] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]
