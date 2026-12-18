"""Clause chunking for contract versions (M4).

A contract version's text is a header line followed by numbered clauses (``2. Price schedule``).
Each clause becomes one chunk, and the header line (contract, version, effective date) is
prefixed to every chunk, so a chunk retrieved on its own still says which version it belongs to.
A chunk never spans two clauses, so a chunk maps to exactly one labelled unit
(contract, version, clause) of the retrieval dataset.
"""

import re
from dataclasses import dataclass

_CLAUSE = re.compile(r"^(\d+)\. (\S.*)$")


@dataclass(frozen=True)
class Chunk:
    clause: int
    text: str


def chunk_contract(text: str) -> list[Chunk]:
    lines = text.strip("\n").split("\n")
    header, body = lines[0], lines[1:]
    chunks: list[Chunk] = []
    clause: int | None = None
    current: list[str] = []

    def close() -> None:
        if clause is not None:
            content = "\n".join(line for line in current if line.strip())
            chunks.append(Chunk(clause, f"{header}\n{content}"))

    for line in body:
        match = _CLAUSE.match(line)
        if match:
            close()
            clause, current = int(match.group(1)), [line]
        elif clause is not None:
            current.append(line)
    close()
    if not chunks:
        raise ValueError("a contract text without numbered clauses")
    if len({c.clause for c in chunks}) != len(chunks):
        raise ValueError("a clause number appears twice")
    return chunks
