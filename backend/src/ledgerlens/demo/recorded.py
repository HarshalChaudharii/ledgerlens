"""The recorded investigation run, and how the demo replays it (M7.3, ADR-0012).

The recording is the frozen, user-authorised live gpt-6-luna run of protocol ``m5-v4`` on
``dev-investigation-v1`` (2026-12-19, ``evaluations/results/...-dev-v4``). It is read only if its
manifest still describes today's protocol, dataset and model, and its predictions are byte for
byte the committed file; otherwise nothing is replayed.

**Replay** runs today's investigation code (the same runner, tools, retrieval, validator and
§6.4 override) with a provider that plays the recorded model turns: configuration B's one final
answer, configuration C's tool calls in order and then its final answer. The model's output is
recorded; everything after it is computed again, so the claim checks and the final label shown
are today's code's, not copied from the file. The replay is refused (``recording_mismatch``)
unless it reproduces what the model saw:

- every B request, and C's first request, must hash to the recorded request: the same task,
  tool results, retrieved chunks, prompt and schema. C's later requests cannot be compared,
  because they contain the provider's own tool-call ids, which the recording did not keep;
- every tool call of the replay must return what it returned in the recording: the same tool,
  arguments, status and evidence ids, step by step.
"""

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any

from ledgerlens.demo.catalogue import EVALUATIONS_DIR, INVESTIGATION, Catalogue
from ledgerlens.evaluation.budget import Price
from ledgerlens.evaluation.providers import Usage
from ledgerlens.investigation.prompts import AgentRequest
from ledgerlens.investigation.protocol import CURRENT
from ledgerlens.investigation.providers import ModelTurn, parse_request
from ledgerlens.investigation.schema import Recommendation

RECORDED_RUN = Path("results/2026-12-19-m5-investigation-live-luna-dev-v4")
# The committed predictions (sha256, LF line endings): a changed file is never replayed.
RECORDED_PREDICTIONS_SHA256 = "efd935feda76e390280c2e1757fbcb4df2c7245e6868b74cb6510982724de5b6"
RECORDED_MODEL = "gpt-6-luna"
RECORDED_DATE = "2026-12-19"


class RecordingMismatch(Exception):
    """The replay did not reproduce what the recorded model saw."""


@dataclass(frozen=True)
class RecordedRow:
    case: str
    config: str
    exception_id: str
    data: dict[str, Any]


class InvestigationRecordings:
    """The recorded run, verified once and indexed by (case, configuration)."""

    def __init__(self, catalogue: Catalogue, evaluations_dir: Path = EVALUATIONS_DIR) -> None:
        self.catalogue = catalogue
        self.run_dir = evaluations_dir / RECORDED_RUN

    @property
    def source(self) -> str:
        return f"evaluations/{RECORDED_RUN.as_posix()}"

    @cached_property
    def _manifest(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            (self.run_dir / "manifest.json").read_text(encoding="utf-8")
        )
        return data

    @cached_property
    def _rows(self) -> dict[tuple[str, str], list[RecordedRow]]:
        manifest = self._manifest
        expected = {
            "status": "completed",
            "protocol": CURRENT.name,
            "dataset": INVESTIGATION.name,
            "fingerprint": self.catalogue.investigation_fingerprint,
            "model": RECORDED_MODEL,
            "predictions_sha256": RECORDED_PREDICTIONS_SHA256,
        }
        actual = {
            "status": manifest["status"],
            "protocol": manifest["protocol"],
            "dataset": manifest["dataset"]["name"],
            "fingerprint": manifest["dataset"]["fingerprint"],
            "model": manifest["model"]["model"],
            "predictions_sha256": manifest["predictions_sha256"],
        }
        if actual != expected:
            return {}  # the recording no longer describes today's protocol or data
        raw = (self.run_dir / "predictions.jsonl").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != RECORDED_PREDICTIONS_SHA256:
            return {}  # not the committed recording
        rows: dict[tuple[str, str], list[RecordedRow]] = {}
        for line in raw.decode("utf-8").splitlines():
            data = json.loads(line)
            row = RecordedRow(data["case"], data["config"], data["exception_id"], data)
            rows.setdefault((row.case, row.config), []).append(row)
        return rows

    @cached_property
    def embedder(self) -> str | None:
        """The embedding model the recording retrieved with (results.json)."""
        results = json.loads((self.run_dir / "results.json").read_text(encoding="utf-8"))
        return str(results["embedder"]) if self._rows else None

    @cached_property
    def price(self) -> Price:
        """The rates the recorded run was charged at (its manifest)."""
        rates = self._manifest["rates_usd_per_mtok"]
        return Price(Decimal(rates["input"]), Decimal(rates["output"]))

    def rows(self, case: str, config: str) -> list[RecordedRow]:
        return list(self._rows.get((case, config), []))

    def available(self, case: str, config: str) -> bool:
        return config in ("B", "C") and bool(self._rows.get((case, config)))


@dataclass
class RecordedProvider:
    """Plays one case's recorded model turns, per exception, and checks each request it may."""

    config: str
    rows: dict[str, RecordedRow]  # by exception id
    name: str = "recorded"
    model: str = RECORDED_MODEL
    deterministic: bool = True
    _turns: dict[str, int] = field(default_factory=dict)

    def _row(self, request: AgentRequest) -> tuple[RecordedRow, int]:
        task, _ = parse_request(request)
        row = self.rows.get(str(task["exception_id"]))
        if row is None:
            raise RecordingMismatch(f"no recorded answer for {task['exception_id']}")
        return row, self._turns.get(row.exception_id, 0)

    def reserve(self, request: AgentRequest) -> Usage:
        row, turn = self._row(request)
        requests = row.data["requests"]
        if turn >= len(requests):
            raise RecordingMismatch(f"{row.exception_id}: more model calls than were recorded")
        entry = requests[turn]
        return Usage(entry["reserved_input_tokens"], entry["reserved_output_tokens"])

    def respond(self, request: AgentRequest) -> ModelTurn:
        row, turn = self._row(request)
        self._turns[row.exception_id] = turn + 1
        data = row.data
        checked = self.config == "B" or turn == 0  # C: later requests hold provider call ids
        if checked and request.sha256 != data["request_hashes"][turn]:
            raise RecordingMismatch(
                f"{row.exception_id}: request {turn + 1} differs from the recorded request"
            )
        usage = Usage(
            data["requests"][turn]["input_tokens"], data["requests"][turn]["output_tokens"]
        )
        calls = [t for t in data["trace"] if t["actor"] == "model"]
        if turn < len(calls):
            step = calls[turn]
            return ModelTurn("tool_call", usage, tool=step["tool"], arguments=step["arguments"])
        if turn != data["model_calls"] - 1:
            raise RecordingMismatch(f"{row.exception_id}: the replay took another path")
        return ModelTurn("final", usage, text=data["raw_output"], served_model=self.model)


def _steps(trace: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            t["actor"],
            t["tool"],
            json.dumps(t["arguments"], sort_keys=True),
            t["status"],
            tuple(t["evidence_ids"]),
        )
        for t in trace
    ]


def check_replay(rec: Recommendation, trace: list[dict[str, Any]], row: RecordedRow) -> None:
    """The replay's tool trace must be the recorded one, step by step."""
    if rec.superseded != row.data["superseded"]:
        raise RecordingMismatch(f"{row.exception_id}: supersession differs from the recording")
    if _steps(trace) != _steps(row.data["trace"]):
        raise RecordingMismatch(f"{row.exception_id}: a tool returned other evidence than recorded")
    if rec.model_calls != row.data["model_calls"]:
        raise RecordingMismatch(f"{row.exception_id}: the replay made other model calls")
