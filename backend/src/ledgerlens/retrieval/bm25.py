"""Okapi BM25 lexical search (M4), in plain Python.

The corpus is a few hundred chunks, so an in-memory inverted index is simpler and more
transparent than an external engine. PostgreSQL full-text search was not used: ``ts_rank`` is
not BM25 (it has no inverse document frequency or length normalisation).

score(q, d) = sum over query terms t of
    idf(t) * f(t, d) * (k1 + 1) / (f(t, d) + k1 * (1 - b + b * |d| / avgdl))
idf(t) = ln(1 + (N - n(t) + 0.5) / (n(t) + 0.5))   (always positive)

Tokens: lowercase letters and digits. A hyphenated token ("hat-02", "2025-11-01") is kept whole
and also split into its parts, so an item code or a date matches exactly and partially.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

K1 = 1.2
B = 0.75
_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "the",
        "to",
        "we",
        "what",
        "with",
        "this",
        "that",
        "do",
        "does",
        "how",
        "which",
        "who",
        "per",
    ]
)


def tokenize(text: str) -> list[str]:
    tokens = []
    for word in _WORD.findall(text.lower()):
        if word in STOPWORDS:
            continue
        tokens.append(word)
        if "-" in word:
            tokens.extend(part for part in word.split("-") if part not in STOPWORDS)
    return tokens


class BM25Index:
    def __init__(self, ids: Sequence[int], texts: Sequence[str]) -> None:
        if len(ids) != len(texts) or len(set(ids)) != len(ids):
            raise ValueError("one unique id per text")
        self.ids = list(ids)
        self._docs = [Counter(tokenize(t)) for t in texts]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avgdl = sum(self._lengths) / len(self._docs) if self._docs else 0.0
        frequency: Counter[str] = Counter()
        for doc in self._docs:
            frequency.update(doc.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - df + 0.5) / (df + 0.5)) for t, df in frequency.items()}

    def scores(self, query: str) -> list[float]:
        terms = tokenize(query)
        result = []
        for doc, length in zip(self._docs, self._lengths, strict=True):
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf:
                    norm = K1 * (1 - B + B * length / self._avgdl)
                    score += self._idf[term] * tf * (K1 + 1) / (tf + norm)
            result.append(score)
        return result

    def search(self, query: str, k: int) -> list[tuple[int, float]]:
        """The top ``k`` (id, score) with a positive score; ties broken by id."""
        ranked = sorted(
            ((i, s) for i, s in zip(self.ids, self.scores(query), strict=True) if s > 0),
            key=lambda pair: (-pair[1], pair[0]),
        )
        return ranked[:k]
