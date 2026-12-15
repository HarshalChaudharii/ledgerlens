"""The amount-formatting series and its analysis, end to end with a mocked OpenAI endpoint.

No network and no key: the real SDK client talks to an ``httpx2.MockTransport`` that answers
from the dataset's own ground truth (as a perfect model would), with specific faults injected.
Expected numbers below are derived by hand from the ground-truth files, not by the code under
test.
"""

import base64
import csv
import hashlib
import json
import shutil
from collections import Counter
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import openai
import pytest

from ledgerlens.evaluation.amount_analysis import (
    ArtifactError,
    analyse,
    pair_category,
    write_outputs,
)
from ledgerlens.evaluation.harness import LiveCallsNotAllowed
from ledgerlens.evaluation.openai_provider import RAW_PROMPT
from ledgerlens.evaluation.series import (
    Phase,
    PhaseNotReady,
    load_series_config,
    main,
    plan,
    plan_json,
    run_phase,
)
from ledgerlens.evaluation.series_budget import LedgerError, SeriesLedger
from ledgerlens.synthetic.amount_variants import VARIANTS, write_variant_datasets
from tests.evaluation.test_openai_provider import _response

REPO = Path(__file__).resolve().parents[3]
CONFIGS = REPO / "evaluations" / "configs"
SERIES_TOML = """\
experiment = "t-series"
dataset = "../datasets/dev"
formats = ["indian", "western", "ungrouped"]
split = "development"
pricing = "pricing.toml"
order_seed = 5
series_limit_usd = "{limit}"
output_dir = "../runs/series"
max_output_tokens = 4000
reasoning_effort = "none"
detail = "high"

[pipelines]
A = "openai-extract-v1"
B = "openai-extract-raw-v1"

[[models]]
label = "mini"
model = "gpt-5.4-mini"
repeats = 3
run_cap_usd = "0.35"

[[models]]
label = "luna"
model = "gpt-6-luna"
repeats = 1
run_cap_usd = "0.05"
"""
HEADER = ("invoice_number", "invoice_date", "supplier_name", "supplier_tax_id", "po_ref")
OPTIONAL = ("service_period", "notes")
LINE = ("item_code", "description", "qty", "unit_price", "tax_rate", "line_net", "line_tax")


class Killed(BaseException):
    """Not an Exception: nothing in the harness catches it, as with a killed process."""


# (model, pipeline, format, doc_id) -> edit of the perfect response; applied in every round.
Fault = Callable[[dict[str, Any]], None]


@pytest.fixture(scope="module")
def dataset_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("series") / "datasets" / "dev"
    write_variant_datasets(root, seed=11, count=2)
    return root


def _truths(dataset_dir: Path) -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Document SHA-256 -> (format, base id, ground truth)."""
    result: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for variant in VARIANTS:
        manifest = json.loads((dataset_dir / variant / "manifest.json").read_text("utf-8"))
        for entry in manifest["documents"]:
            truth = json.loads((dataset_dir / variant / entry["ground_truth"]).read_text("utf-8"))
            result[entry["document_sha256"]] = (variant, entry["id"], truth)
    return result


def _perfect(truth: dict[str, Any], raw: bool) -> dict[str, Any]:
    invoice = truth["invoice"]
    printed = {a["field"]: a["text"] for a in truth["printed_amounts"]}
    lines = []
    for index, line in enumerate(invoice["lines"]):
        out = {k: line.get(k) for k in LINE}
        if raw:
            for name in ("unit_price", "line_net", "line_tax"):
                out[name] = printed.get(f"lines[{index}].{name}")
        lines.append(out)
    response = {k: invoice.get(k) for k in (*HEADER, *OPTIONAL)}
    response["lines"] = lines
    for name in ("subtotal", "tax_total", "total"):
        response[name] = printed[name] if raw else invoice[name]
    return response


class Endpoint:
    def __init__(self, dataset_dir: Path, faults: dict[tuple[str, str, str, str], Fault]) -> None:
        self.truths = _truths(dataset_dir)
        self.faults = faults
        self.requests = 0
        self.usage: dict[str, tuple[int, int]] = {}  # doc_id -> reported usage (default below)
        self.kill_at: int | None = None  # simulate the process dying during this request

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        if self.requests == self.kill_at:
            raise Killed
        body = json.loads(request.content)
        data_url = body["input"][0]["content"][0]["file_data"]
        document = base64.b64decode(data_url.split(",", 1)[1])
        variant, doc_id, truth = self.truths[hashlib.sha256(document).hexdigest()]
        raw = body["instructions"] == RAW_PROMPT
        answer = _perfect(truth, raw)
        key = (body["model"], "B" if raw else "A", variant, doc_id)
        if key in self.faults:
            self.faults[key](answer)
        usage = self.usage.get(doc_id, (1000, 200))
        return httpx2.Response(200, json=_response(text=json.dumps(answer), usage=usage))


def _setup(tmp_path: Path, dataset_dir: Path, limit: str = "1.00") -> Path:
    configs = tmp_path / "configs"
    configs.mkdir()
    shutil.copytree(dataset_dir, tmp_path / "datasets" / "dev")
    (configs / "pricing.toml").write_bytes((CONFIGS / "pricing.toml").read_bytes())
    path = configs / "series.toml"
    path.write_text(SERIES_TOML.format(limit=limit), encoding="utf-8")
    return path


def _client_factory(endpoint: Endpoint) -> Callable[[], openai.OpenAI]:
    def make() -> openai.OpenAI:
        return openai.OpenAI(
            api_key="sk-test-not-a-key",
            http_client=httpx2.Client(transport=httpx2.MockTransport(endpoint)),
            max_retries=0,
        )

    return make


@pytest.fixture
def setup(tmp_path: Path, dataset_dir: Path) -> Callable[..., tuple[Path, Endpoint]]:
    """A series config in tmp_path and a mocked endpoint."""

    def make(
        faults: dict[tuple[str, str, str, str], Fault] | None = None, limit: str = "1.00"
    ) -> tuple[Path, Endpoint]:
        return _setup(tmp_path, dataset_dir, limit), Endpoint(dataset_dir, faults or {})

    return make


def _gold_counts(dataset_dir: Path) -> dict[str, int]:
    """Printed money values per base invoice, read straight from the ground truth."""
    counts = {}
    for path in sorted((dataset_dir / "indian" / "ground_truth").glob("*.json")):
        counts[path.stem] = len(json.loads(path.read_text("utf-8"))["printed_amounts"])
    return counts


# --- the plan -------------------------------------------------------------------------------


def test_the_committed_plan_is_deterministic_and_balanced() -> None:
    config = load_series_config(CONFIGS / "m2-07-amount-format-series.toml")
    manifest = json.loads(
        (
            REPO / "evaluations/datasets/synthetic-invoices/dev-amount-format-v1/manifest.json"
        ).read_text("utf-8")
    )
    ids = manifest["base_ids"]
    planned = plan(config, ids)
    assert planned == plan(config, ids)
    assert len(planned) == 37  # 36 + the replacement of the interrupted mini-r3-b1
    assert sum(len(p.document_order) for p in planned) == 444
    assert [p.position for p in planned] == list(range(1, 38))
    assert [p.run_id for p in planned if p.replaces] == ["mini-r3-b1-rerun"]
    conditions = {f"{p}{i}" for p in "AB" for i in (1, 2, 3)}
    pilot = [p for p in planned if p.phase == "pilot"]
    assert [p.position for p in pilot] == list(range(1, 13))  # the pilot runs first
    for label, rounds in (("mini", 3), ("luna", 3)):
        for round_ in range(1, rounds + 1):
            runs = [p for p in planned if p.model_label == label and p.round == round_]
            assert {p.condition for p in runs} == conditions  # every round has all six
        assert not [p for p in planned if p.model_label == label and p.round > rounds]
    # Round 2 completes before round 3 starts.
    assert max(p.position for p in planned if p.round == 2) < min(
        p.position for p in planned if p.round == 3
    )
    for p in planned:
        assert sorted(p.document_order) == sorted(ids)
    assert len({p.document_order for p in planned}) > 1  # orders are shuffled per run
    assert {p.prompt_version for p in planned if p.pipeline == "A"} == {"openai-extract-v1"}
    assert {p.prompt_version for p in planned if p.pipeline == "B"} == {"openai-extract-raw-v1"}


def test_raising_luna_repeats_left_the_executed_pilot_plan_unchanged() -> None:
    """The pilot ran under the plan with one Luna round; its runs must be identical now."""
    config = load_series_config(CONFIGS / "m2-07-amount-format-series.toml")
    pilot_plan = REPO / "evaluations/results/2026-12-14-m2-07-amount-format-pilot/series/plan.json"
    executed = [row for row in json.loads(pilot_plan.read_text("utf-8")) if row["phase"] == "pilot"]
    ids = json.loads(
        (
            REPO / "evaluations/datasets/synthetic-invoices/dev-amount-format-v1/manifest.json"
        ).read_text("utf-8")
    )["base_ids"]
    now = json.loads(plan_json(plan(config, ids)))
    assert [row for row in now if row["phase"] == "pilot"] == executed
    assert len(executed) == 12


def test_dry_run_makes_no_call_and_needs_no_key(capsys: pytest.CaptureFixture[str]) -> None:
    config = CONFIGS / "m2-07-amount-format-series.toml"
    assert main(["--config", str(config), "--phase", "pilot", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "phase pilot: 144 calls" in out
    assert "phase repeats: 300 calls" in out
    assert "> run cap!" not in out  # every run's upper bound fits its cap


def test_live_series_needs_allow_live(setup: Any) -> None:
    config, endpoint = setup()
    with pytest.raises(LiveCallsNotAllowed):
        run_phase(config, "pilot", client_factory=_client_factory(endpoint))
    assert endpoint.requests == 0


def test_repeats_refused_before_the_pilot(setup: Any) -> None:
    config, endpoint = setup()
    with pytest.raises(PhaseNotReady):
        run_phase(config, "repeats", allow_live=True, client_factory=_client_factory(endpoint))
    assert endpoint.requests == 0


# --- execution ------------------------------------------------------------------------------


def test_series_runs_every_planned_call_once_and_never_repeats(setup: Any) -> None:
    config, endpoint = setup()
    factory = _client_factory(endpoint)
    result = run_phase(config, "pilot", allow_live=True, client_factory=factory)
    assert result.stopped is None and len(result.executed) == 12
    assert endpoint.requests == 24  # 12 runs x 2 invoices
    again = run_phase(config, "pilot", allow_live=True, client_factory=factory)
    assert again.executed == () and len(again.skipped) == 12
    assert endpoint.requests == 24  # a restart repeats nothing
    result = run_phase(config, "repeats", allow_live=True, client_factory=factory)
    assert len(result.executed) == 12 and endpoint.requests == 48

    series = config.parent.parent / "runs" / "series"
    events = [json.loads(x) for x in (series / "runs.jsonl").read_text("utf-8").splitlines()]
    assert Counter(e["event"] for e in events) == {"start": 24, "end": 24}
    ledger = SeriesLedger.open(series / "ledger.jsonl", Decimal("1.00"))
    assert ledger.calls == 48 and ledger.unsettled == ()
    total = sum(Decimal(e["cost_usd"]) for e in events if "cost_usd" in e)
    assert ledger.total_usd == total
    manifest = json.loads((series / "runs" / "mini-r2-b1" / "manifest.json").read_text("utf-8"))
    assert manifest["series"]["round"] == 2 and manifest["amount_mode"] == "raw"
    planned = json.loads((series / "plan.json").read_text("utf-8"))
    entry = next(p for p in planned if p["run_id"] == "mini-r2-b1")
    assert manifest["document_order"] == entry["document_order"]  # executed in planned order
    predictions = (series / "runs" / "mini-r2-b1" / "predictions.jsonl").read_text("utf-8")
    assert all(json.loads(x)["started_at"] for x in predictions.splitlines())
    # Pipeline B keeps the raw transcription and traces every normalisation.
    assert "Rs. " in predictions or "," in predictions
    assert (series / "runs" / "mini-r2-b1" / "normalisation.jsonl").exists()
    assert not (series / "runs" / "mini-r2-a1" / "normalisation.jsonl").exists()


def test_series_limit_stops_before_any_call_it_cannot_afford(setup: Any) -> None:
    config, endpoint = setup(limit="0.001")
    result = run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    assert endpoint.requests == 0
    assert result.stopped is not None and "aborted_budget" in result.stopped
    assert len(result.executed) == 1  # the first run started, made no call, and stopped all
    assert result.ledger["calls"] == 0


def test_series_stops_when_every_call_fails(setup: Any, tmp_path: Path) -> None:
    config, _ = setup()

    def unauthorised(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"error": {"message": "bad key"}})

    def factory() -> openai.OpenAI:
        return openai.OpenAI(
            api_key="sk-test-not-a-key",
            http_client=httpx2.Client(transport=httpx2.MockTransport(unauthorised)),
            max_retries=0,
        )

    result = run_phase(config, "pilot", allow_live=True, client_factory=factory)
    assert result.stopped is not None and "every call failed" in result.stopped
    assert len(result.executed) == 1
    assert Decimal(result.ledger["total_usd"]) == 0  # 401: not billed


# --- analysis -------------------------------------------------------------------------------


def _set_line(index: int, name: str, value: Any) -> Fault:
    def edit(answer: dict[str, Any]) -> None:
        answer["lines"][index][name] = value

    return edit


def _set(name: str, value: Any) -> Fault:
    def edit(answer: dict[str, Any]) -> None:
        answer[name] = value

    return edit


def test_analysis_counts_match_hand_derived_expectations(
    setup: Any, dataset_dir: Path, tmp_path: Path
) -> None:
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t2 = next(d for d, t in templates.items() if t == "T2")
    t1 = next(d for d, t in templates.items() if t == "T1")
    faults = {
        # Mini, B, Indian: an impossible grouping -> rejected; that invoice is a schema failure.
        ("gpt-5.4-mini", "B", "indian", t1): _set_line(0, "unit_price", "1,2345.00"),
        # Mini, A, Western: a wrong total -> one incorrect value.
        ("gpt-5.4-mini", "A", "western", t2): _set("total", "1.00"),
        # Luna, A, Indian: a line tax that T2 does not print -> one unsupported value.
        ("gpt-6-luna", "A", "indian", t2): _set_line(0, "line_tax", "1.00"),
        # Luna, B, ungrouped: "Rs. " added to a line amount -> correct, but not an exact copy.
        ("gpt-6-luna", "B", "ungrouped", t1): lambda a: a["lines"][0].update(
            line_net="Rs. " + a["lines"][0]["line_net"]
        ),
    }
    config, endpoint = setup(faults)
    factory = _client_factory(endpoint)
    assert run_phase(config, "pilot", allow_live=True, client_factory=factory).stopped is None
    series = config.parent.parent / "runs" / "series"
    result = analyse(series, config.parent.parent / "datasets" / "dev")

    counts = _gold_counts(dataset_dir)
    n = sum(counts.values())
    assert result["runs_analysed"] == 12 and len(result["runs_not_run"]) == 12
    acc = result["monetary_accuracy"]
    assert acc["mini|B|indian"] == {
        "total": n,
        "correct": counts[t2],
        "incorrect": 0,
        "missing": 0,
        "rejected": 1,
        "unavailable": counts[t1] - 1,
        "accuracy": counts[t2] / n,
    }
    assert acc["mini|A|western"]["incorrect"] == 1
    assert acc["mini|A|western"]["correct"] == n - 1
    for key in ("mini|A|indian", "mini|A|ungrouped", "luna|A|indian", "luna|B|ungrouped"):
        assert acc[key]["correct"] == n, key  # unsupported and prefixed values are not errors

    assert result["unsupported_values"] == {"luna|A|indian": 1}
    raw = result["raw_transcription"]
    assert raw["luna|ungrouped"]["number_exact"] == 1
    assert raw["luna|ungrouped"]["exact"] == n - 1
    assert raw["mini|indian"]["mismatch"] == 1  # the rejected string is not what was printed
    norm = result["normalisation"]
    assert norm["rejected"] == 1 and norm["reasons"] == {"invalid_grouping": 1}
    assert norm["documents"] == [f"mini-r1-b1/{t1}"]

    pairs = result["paired"]
    b_iu = pairs["B: indian vs ungrouped"]["mini"]["pooled_over_rounds"]
    assert b_iu["pairs"] == n
    assert b_iu["missing"] == counts[t1]  # every value of the failed invoice
    assert b_iu["both_correct"] == counts[t2]
    assert b_iu["pp_difference"] == pytest.approx(counts[t1] * 100 / n)
    assert b_iu["invoices"] == {"second_better": 1, "first_better": 0, "equal": 1}
    ab_w = pairs["western: A vs B"]["mini"]["pooled_over_rounds"]
    assert ab_w["first_wrong_second_right"] == 1 and ab_w["both_correct"] == n - 1
    assert ab_w["pp_difference"] == pytest.approx(100 / n)
    # Indian vs Western is restricted to values whose printed figures differ (>= 1 lakh).
    differing = pairs["A: indian vs western (strings differ)"]["mini"]["pooled_over_rounds"]
    assert 0 < differing["pairs"] < n

    cq = result["cost_quality"]["mini|B|indian"]
    assert cq["normalisation_failures"] == 1 and cq["schema_failures"] == 1
    assert cq["provider_errors"] == 0 and cq["attempted"] == 2
    assert cq["input_tokens"] == 2000 and cq["output_tokens"] == 400
    assert cq["primary_exact_documents"] == 1  # only the untouched invoice
    assert result["consistency"] == {}  # one round only so far

    out = tmp_path / "out"
    write_outputs(result, out)
    rows = list(csv.DictReader((out / "monetary-errors.csv").read_text("utf-8").splitlines()))
    statuses = Counter(r["status"] for r in rows)
    assert statuses["rejected"] == 1 and statuses["incorrect"] == 1
    assert statuses["unsupported"] == 1
    rejected = next(r for r in rows if r["status"] == "rejected")
    assert (rejected["raw"], rejected["reason"]) == ("1,2345.00", "invalid_grouping")
    assert rejected["field_id"].startswith("lines[0:")
    paired_rows = list(csv.DictReader((out / "paired-results.csv").read_text("utf-8").splitlines()))
    assert paired_rows and all(r["field_id"] for r in paired_rows)
    assert "| mini | B | indian |" in (out / "comparison.md").read_text("utf-8")
    assert "_outcomes" not in json.loads((out / "comparison.json").read_text("utf-8"))


def test_consistency_across_rounds(setup: Any, dataset_dir: Path) -> None:
    calls: Counter[str] = Counter()
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t1 = next(d for d, t in templates.items() if t == "T1")

    def flaky(answer: dict[str, Any]) -> None:  # wrong in one round of three only
        calls["n"] += 1
        if calls["n"] == 2:
            answer["subtotal"] = "2.00"

    config, endpoint = setup({("gpt-5.4-mini", "A", "ungrouped", t1): flaky})
    factory = _client_factory(endpoint)
    run_phase(config, "pilot", allow_live=True, client_factory=factory)
    run_phase(config, "repeats", allow_live=True, client_factory=factory)
    result = analyse(
        config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"
    )
    n = sum(_gold_counts(dataset_dir).values())
    c = result["consistency"]["mini|A|ungrouped"]
    assert c["values"] == n and c["varies"] == 1 and c["identical_correct"] == n - 1
    assert c["wrong_in_rounds"] == {"0": n - 1, "1": 1, "2": 0, "3": 0}
    assert c["identical_wrong"] == 0 and c["missing"] == 0
    assert c["accuracy_min"] == pytest.approx((n - 1) / n) and c["accuracy_max"] == 1.0
    assert sorted(c["accuracy_per_round"]) == pytest.approx([(n - 1) / n, 1.0, 1.0])
    assert "luna|A|indian" not in result["consistency"]  # one round only


def test_a_wrong_value_that_recurs_in_every_round(setup: Any, dataset_dir: Path) -> None:
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t2 = next(d for d, t in templates.items() if t == "T2")
    config, endpoint = setup({("gpt-5.4-mini", "A", "western", t2): _set("total", "1.00")})
    factory = _client_factory(endpoint)
    run_phase(config, "pilot", allow_live=True, client_factory=factory)
    run_phase(config, "repeats", allow_live=True, client_factory=factory)
    result = analyse(
        config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"
    )
    n = sum(_gold_counts(dataset_dir).values())
    c = result["consistency"]["mini|A|western"]
    assert c["identical_wrong"] == 1 and c["identical_correct"] == n - 1
    assert c["wrong_in_rounds"] == {"0": n - 1, "1": 0, "2": 0, "3": 1}
    assert "luna|A|western" not in result["consistency"]  # one Luna round in this fixture


def _printed(dataset_dir: Path, variant: str, doc_id: str) -> dict[str, str]:
    truth = json.loads((dataset_dir / variant / "ground_truth" / f"{doc_id}.json").read_text())
    return {a["field"]: a["text"] for a in truth["printed_amounts"]}


def test_identically_printed_values_and_repeated_wrong_values(
    setup: Any, dataset_dir: Path, tmp_path: Path
) -> None:
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t2 = next(d for d, t in templates.items() if t == "T2")

    def degenerate(answer: dict[str, Any]) -> None:  # every line price and net -> "1.5"
        for line in answer["lines"]:
            line["unit_price"] = line["line_net"] = "1.5"

    config, endpoint = setup({("gpt-5.4-mini", "A", "indian", t2): degenerate})
    run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    result = analyse(
        config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"
    )
    # Expected from the ground truth: values whose Indian and Western strings are equal.
    same = 0
    same_broken = 0
    for doc_id in templates:
        indian, western = (
            _printed(dataset_dir, "indian", doc_id),
            _printed(dataset_dir, "western", doc_id),
        )
        for field, text in indian.items():
            if western[field] == text:
                same += 1
                if doc_id == t2 and field.endswith((".unit_price", ".line_net")):
                    same_broken += 1
    assert 0 < same_broken < same
    s = result["identical_print"]["mini|A|1"]
    assert s["values"] == same
    assert s["indian"]["correct"] == same - same_broken
    assert s["western"]["correct"] == same
    assert (s["western_only"], s["indian_only"]) == (same_broken, 0)
    assert result["identical_print"]["luna|A|1"]["indian"]["correct"] == same

    lines = len(
        json.loads((dataset_dir / "indian" / "ground_truth" / f"{t2}.json").read_text())["invoice"][
            "lines"
        ]
    )
    assert result["repeated_values"] == [
        {
            "run_id": "mini-r1-a1",
            "model": "mini",
            "condition": "A1",
            "amount_format": "indian",
            "round": 1,
            "doc_id": t2,
            "value": "1.5",
            "forms": ["1.5"],
            "fields": 2 * lines,
        }
    ]
    write_outputs(result, tmp_path / "out")
    markdown = (tmp_path / "out" / "comparison.md").read_text("utf-8")
    assert f"| mini-r1-a1 | mini A1 (indian) | 1 | {t2} | `1.5` | `1.5` | {2 * lines} |" in markdown


@pytest.mark.parametrize(
    ("first", "second", "category"),
    [
        ("correct", "correct", "both_correct"),
        ("incorrect", "incorrect", "both_wrong"),
        ("incorrect", "correct", "first_wrong_second_right"),
        ("correct", "incorrect", "first_right_second_wrong"),
        ("correct", "unavailable", "missing"),
        ("rejected", "correct", "missing"),
        ("missing", "missing", "missing"),
    ],
)
def test_pair_categories(first: str, second: str, category: str) -> None:
    assert pair_category(first, second) == category


# --- GPT review of 5d4a6f2: regression tests ------------------------------------------------


def _paths(config: Path) -> tuple[Path, Path]:
    return config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"


def test_a_run_that_made_no_call_gets_no_accuracy(setup: Any) -> None:
    config, endpoint = setup(limit="0.001")
    run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    result = analyse(*_paths(config))
    assert result["runs_analysed"] == 0
    assert result["monetary_accuracy"] == {} and result["paired"] == {
        name: {} for name in result["paired"]
    }
    assert result["cost_quality"] == {}
    [incomplete] = result["runs_incomplete"]
    assert incomplete["status"] == "aborted_budget" and incomplete["calls"] == 0
    assert incomplete["series_limit_reached"] is True
    assert "series limit" in incomplete["budget_message"]


def test_a_partially_executed_aborted_run_is_reported_but_not_measured(
    setup: Any, dataset_dir: Path
) -> None:
    config, endpoint = setup()
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    endpoint.usage = {doc: (10_000_000, 0) for doc in templates}  # every call costs > any cap
    result_phase = run_phase(
        config, "pilot", allow_live=True, client_factory=_client_factory(endpoint)
    )
    assert result_phase.stopped is not None and endpoint.requests == 1
    result = analyse(*_paths(config))
    assert result["runs_analysed"] == 0 and result["monetary_accuracy"] == {}
    [incomplete] = result["runs_incomplete"]
    assert incomplete["status"] == "aborted_budget" and incomplete["calls"] == 1
    assert Decimal(incomplete["cost_usd"]) > 0  # its spending is kept


def test_completed_runs_are_measured_beside_an_incomplete_one(
    setup: Any, dataset_dir: Path
) -> None:
    config, endpoint = setup()
    factory = _client_factory(endpoint)
    run_phase(config, "pilot", allow_live=True, client_factory=factory)
    series, dataset = _paths(config)
    # A later run stops early (made-up manifest status): only the completed ones count.
    manifest_file = series / "runs" / "luna-r1-a1" / "manifest.json"
    manifest = json.loads(manifest_file.read_text("utf-8"))
    manifest["status"] = "aborted_budget"
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    result = analyse(series, dataset)
    assert result["runs_analysed"] == 11
    assert "luna|A|indian" not in result["monetary_accuracy"]
    assert [r["run_id"] for r in result["runs_incomplete"]] == ["luna-r1-a1"]


def test_rejections_on_unmatched_lines_are_still_counted(setup: Any, dataset_dir: Path) -> None:
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t1 = next(d for d, t in templates.items() if t == "T1")

    def wrong_code_and_amount(answer: dict[str, Any]) -> None:
        answer["lines"][0]["item_code"] = "ZZZ-99"  # matches no gold line
        answer["lines"][0]["unit_price"] = "1,2345.00"

    config, endpoint = setup({("gpt-5.4-mini", "B", "indian", t1): wrong_code_and_amount})
    run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    result = analyse(*_paths(config))
    norm = result["normalisation"]
    assert norm["rejected"] == 1
    assert norm["reasons"] == {"invalid_grouping": 1}
    assert norm["rejected_without_gold_field"] == 1
    assert norm["rejected_documents"] == 1
    assert norm["documents"] == [f"mini-r1-b1/{t1}"]
    # Every normalised value of every B document is in the denominator (2 docs x 6 B runs).
    printed = sum(_gold_counts(dataset_dir).values())
    assert norm["amounts_normalised"] == 6 * printed
    assert norm["rejection_rate"] == pytest.approx(1 / (6 * printed))


def test_rejection_rows_stay_visible_in_the_error_file(
    setup: Any, dataset_dir: Path, tmp_path: Path
) -> None:
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t1 = next(d for d, t in templates.items() if t == "T1")

    def extra_line(answer: dict[str, Any]) -> None:
        extra = dict(answer["lines"][0], item_code="EXTRA-1", description="Not on the invoice")
        answer["lines"].append({**extra, "line_net": "12,34,56.78"})

    config, endpoint = setup({("gpt-6-luna", "B", "western", t1): extra_line})
    run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    result = analyse(*_paths(config))
    write_outputs(result, tmp_path / "out")
    rows = list(
        csv.DictReader((tmp_path / "out" / "monetary-errors.csv").read_text("utf-8").splitlines())
    )
    [row] = [r for r in rows if r["status"] == "rejected_unaligned"]
    assert (row["raw"], row["reason"]) == ("12,34,56.78", "invalid_grouping")


def _pilot(setup: Any) -> tuple[Path, Callable[[], openai.OpenAI]]:
    config, endpoint = setup()
    factory = _client_factory(endpoint)
    assert run_phase(config, "pilot", allow_live=True, client_factory=factory).stopped is None
    return config, factory


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"status": "aborted_budget"}, "is aborted_budget"),
        ({"provider_errors": 2, "documents_attempted": 2}, "every call failed"),
    ],
)
def test_repeats_need_a_successful_pilot_not_just_end_events(
    setup: Any, change: dict[str, Any], message: str
) -> None:
    config, factory = _pilot(setup)
    series, _ = _paths(config)
    manifest_file = series / "runs" / "mini-r1-a1" / "manifest.json"
    manifest = json.loads(manifest_file.read_text("utf-8"))
    manifest_file.write_text(json.dumps({**manifest, **change}), encoding="utf-8")
    with pytest.raises(PhaseNotReady, match=message):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)


def test_a_missing_or_empty_ledger_after_execution_is_refused(setup: Any) -> None:
    config, factory = _pilot(setup)
    series, _ = _paths(config)
    ledger = series / "ledger.jsonl"
    ledger.write_bytes(b"")
    with pytest.raises(LedgerError, match="empty"):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)
    ledger.unlink()
    with pytest.raises(LedgerError, match="missing"):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)


# --- the ledger reconciles with the run records before any call (GPT review of 08f7446) -------


def _pilot_with_endpoint(setup: Any) -> tuple[Path, Endpoint, Callable[[], openai.OpenAI]]:
    config, endpoint = setup()
    factory = _client_factory(endpoint)
    assert run_phase(config, "pilot", allow_live=True, client_factory=factory).stopped is None
    return config, endpoint, factory


def _refused_without_a_call(
    config: Path,
    endpoint: Endpoint,
    factory: Callable[[], openai.OpenAI],
    message: str,
    phase: Phase = "repeats",
) -> None:
    before = endpoint.requests
    with pytest.raises(LedgerError, match=message):
        run_phase(config, phase, allow_live=True, client_factory=factory)
    assert endpoint.requests == before


def test_a_header_only_ledger_is_refused_when_runs_show_spending(setup: Any) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    ledger = series / "ledger.jsonl"
    header = ledger.read_text("utf-8").splitlines()[0]
    ledger.write_text(header + "\n", encoding="utf-8")  # parses, but spending reads as zero
    _refused_without_a_call(config, endpoint, factory, "not settled in the ledger")
    assert main(["--config", str(config), "--phase", "repeats", "--allow-live"]) == 7
    assert endpoint.requests == 24


def test_a_partially_truncated_ledger_is_refused(setup: Any) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    ledger = series / "ledger.jsonl"
    lines = ledger.read_text("utf-8").splitlines()
    last_call = json.loads(lines[-1])["call_id"]
    ledger.write_text("\n".join(lines[:-2]) + "\n", encoding="utf-8")  # last call cut off
    _refused_without_a_call(config, endpoint, factory, f"{last_call}: in the run records")


def test_a_ledger_cost_that_disagrees_with_the_run_records_is_refused(setup: Any) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    ledger = series / "ledger.jsonl"
    lines = ledger.read_text("utf-8").splitlines()
    settle = json.loads(lines[-1])
    lines[-1] = json.dumps({**settle, "cost_usd": "0"}, sort_keys=True)
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _refused_without_a_call(config, endpoint, factory, "disagree on cost")


def test_a_truncated_run_record_is_refused(setup: Any) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    (series / "runs.jsonl").write_bytes(b"")  # every pilot run would look unstarted: re-run
    _refused_without_a_call(config, endpoint, factory, "has no start record", phase="pilot")


def test_a_started_run_without_end_or_ledger_entries_is_refused(setup: Any) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    with (series / "runs.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"event": "start", "run_id": "mini-r2-a1"}) + "\n")
    _refused_without_a_call(config, endpoint, factory, "never finished, and has no ledger")


def test_an_intact_ledger_reconciles_and_the_dry_run_reports_it(
    setup: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    config, endpoint, _ = _pilot_with_endpoint(setup)
    assert main(["--config", str(config), "--phase", "repeats", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "series state: 24 calls" in out
    assert "reconciles with the run records" in out
    assert endpoint.requests == 24


# --- replacing a run interrupted mid-run --------------------------------------------------------


def _with_replacements(config: Path, run_ids: list[str]) -> None:
    lines = [x for x in config.read_text("utf-8").splitlines() if not x.startswith("replacements")]
    text = "\n".join(lines).replace(
        'detail = "high"', f'detail = "high"\nreplacements = {json.dumps(run_ids)}'
    )
    config.write_text(text + "\n", encoding="utf-8")


def _interrupted(series: Path) -> str:
    events = [json.loads(line) for line in (series / "runs.jsonl").read_text("utf-8").splitlines()]
    ended = {e["run_id"] for e in events if e["event"] == "end"}
    (run_id,) = [
        str(e["run_id"]) for e in events if e["event"] == "start" and e["run_id"] not in ended
    ]
    return run_id


def test_an_interrupted_run_is_replaced_and_completes_the_design(
    setup: Any, dataset_dir: Path
) -> None:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    series, _ = _paths(config)
    endpoint.kill_at = endpoint.requests + 4  # the 2nd call of the repeats' 2nd run
    with pytest.raises(Killed):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)
    lost = _interrupted(series)
    ledger = SeriesLedger.open(series / "ledger.jsonl", Decimal("1.00"))
    assert ledger.unsettled == (f"{lost}/{ledger.unsettled[0].split('/')[1]}",)

    # Replacing a run that completed is refused before any call.
    completed = json.loads((series / "runs.jsonl").read_text("utf-8").splitlines()[-3])["run_id"]
    _with_replacements(config, [completed])
    before = endpoint.requests
    with pytest.raises(ValueError, match="was not interrupted"):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)
    assert endpoint.requests == before

    old_plan = (series / "plan.json").read_bytes()
    _with_replacements(config, [lost])
    result = run_phase(config, "repeats", allow_live=True, client_factory=factory)
    assert result.stopped is None
    assert result.executed[-1] == f"{lost}-rerun" and lost in result.skipped
    assert result.ledger["unsettled_calls"] == [ledger.unsettled[0]]  # still charged
    archived = series / f"plan-{hashlib.sha256(old_plan).hexdigest()[:12]}.json"
    assert archived.read_bytes() == old_plan
    rows = json.loads((series / "plan.json").read_text("utf-8"))
    rerun = rows[-1]
    original = next(r for r in rows if r["run_id"] == lost)
    assert rerun["replaces"] == lost and "replaces" not in original
    same = ("round", "condition", "model", "prompt_version", "document_order")
    assert {k: rerun[k] for k in same} == {k: original[k] for k in same}

    analysis = analyse(series, config.parent.parent / "datasets" / "dev")
    assert analysis["runs_interrupted_and_replaced"] == [lost]
    assert analysis["runs_not_run"] == []
    model, _, fmt = (original["model_label"], None, original["amount_format"])
    key = f"{model}|{original['pipeline']}|{fmt}"
    assert analysis["consistency"][key]["rounds"] == [1, 2, 3]


# --- numerical vs lexical equality (GPT review of c742e10) -------------------------------------


def test_numerically_equal_wrong_values_count_as_identical(setup: Any, dataset_dir: Path) -> None:
    """``7.0`` and ``7.00`` are the same amount: identical numerically, different lexically."""
    templates = json.loads((dataset_dir / "manifest.json").read_text("utf-8"))["templates"]
    t1 = next(d for d, t in templates.items() if t == "T1")
    t2 = next(d for d, t in templates.items() if t == "T2")
    rounds: Counter[str] = Counter()

    def total_as(doc: str) -> Fault:
        def edit(answer: dict[str, Any]) -> None:
            rounds[doc] += 1
            answer["total"] = "7.0" if rounds[doc] == 2 else "7.00"

        return edit

    def degenerate(answer: dict[str, Any]) -> None:  # one wrong amount, two spellings
        for i, line in enumerate(answer["lines"]):
            line["unit_price"] = line["line_net"] = "1.5" if i % 2 else "1.50"

    faults = {
        ("gpt-5.4-mini", "A", "western", t1): total_as(t1),
        ("gpt-5.4-mini", "A", "indian", t2): degenerate,
    }
    config, endpoint = setup(faults)
    factory = _client_factory(endpoint)
    run_phase(config, "pilot", allow_live=True, client_factory=factory)
    run_phase(config, "repeats", allow_live=True, client_factory=factory)
    result = analyse(
        config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"
    )
    c = result["consistency"]["mini|A|western"]
    assert (c["identical_wrong"], c["varies"]) == (1, 0)
    assert (c["lexical"]["identical_wrong"], c["lexical"]["varies"]) == (0, 1)
    lines = len(
        json.loads((dataset_dir / "indian" / "ground_truth" / f"{t2}.json").read_text())["invoice"][
            "lines"
        ]
    )
    repeated = [r for r in result["repeated_values"] if r["run_id"] == "mini-r1-a1"]
    assert len(repeated) == 1
    assert repeated[0]["fields"] == 2 * lines  # both spellings counted as one amount
    assert repeated[0]["forms"] == (["1.5", "1.50"] if lines > 1 else ["1.50"])


# --- artefact integrity (GPT review of c742e10) -------------------------------------------------


def _completed_series(setup: Any) -> tuple[Path, Path]:
    config, endpoint = setup()
    run_phase(config, "pilot", allow_live=True, client_factory=_client_factory(endpoint))
    return config.parent.parent / "runs" / "series", config.parent.parent / "datasets" / "dev"


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _edit_manifest(run_dir: Path, **changes: Any) -> None:
    manifest = json.loads((run_dir / "manifest.json").read_text("utf-8"))
    for key, value in changes.items():
        if key == "series":
            manifest["series"] = {**manifest["series"], **value}
        else:
            manifest[key] = value
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_a_duplicate_prediction_is_refused_not_silently_resolved(setup: Any) -> None:
    series, dataset = _completed_series(setup)
    predictions = series / "runs" / "luna-r1-a1" / "predictions.jsonl"
    rows = _rows(predictions)
    _write_rows(predictions, [*rows, rows[0]])  # a second record for one invoice
    with pytest.raises(ArtifactError, match="duplicate predictions"):
        analyse(series, dataset)


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        ("drop_prediction", "predictions, but the manifest records"),
        ("reorder_predictions", "differs from the manifest's document order"),
        ("unexpected_invoice", "invoices differ from the plan"),
        ("wrong_condition", "condition is"),
        ("wrong_metrics", "differs from a recomputation"),
    ],
)
def test_inconsistent_run_records_are_refused(setup: Any, tamper: str, message: str) -> None:
    series, dataset = _completed_series(setup)
    run_dir = series / "runs" / "mini-r1-b2"
    predictions = run_dir / "predictions.jsonl"
    rows = _rows(predictions)
    if tamper == "drop_prediction":
        _write_rows(predictions, rows[:-1])
    elif tamper == "reorder_predictions":
        _write_rows(predictions, rows[::-1])
    elif tamper == "unexpected_invoice":  # consistent with the manifest, not with the plan
        rows[-1]["doc_id"] = "doc-9999"
        _write_rows(predictions, rows)
        _edit_manifest(run_dir, document_order=[r["doc_id"] for r in rows])
    elif tamper == "wrong_condition":
        _edit_manifest(run_dir, series={"condition": "B3"})
    else:
        metrics = json.loads((run_dir / "metrics.json").read_text("utf-8"))
        metrics["document_exact_match_rate"] = 0.5
        (run_dir / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    with pytest.raises(ArtifactError, match=message):
        analyse(series, dataset)


# --- incremental persistence of an interrupted run (GPT review of c742e10) ----------------------


def _killed_mid_run(setup: Any) -> tuple[Path, Endpoint, Callable[[], openai.OpenAI], str]:
    config, endpoint, factory = _pilot_with_endpoint(setup)
    endpoint.kill_at = endpoint.requests + 4  # the 2nd call of the repeats' 2nd run
    with pytest.raises(Killed):
        run_phase(config, "repeats", allow_live=True, client_factory=factory)
    series, _ = _paths(config)
    return config, endpoint, factory, _interrupted(series)


def test_an_interrupted_run_keeps_its_completed_responses(setup: Any) -> None:
    config, _, _, lost = _killed_mid_run(setup)
    series, dataset = _paths(config)
    run_dir = series / "runs" / lost
    journal = _rows(run_dir / "predictions.partial.jsonl")
    assert len(journal) == 1 and journal[0]["error"] is None and journal[0]["raw"]
    assert not (run_dir / "manifest.json").exists()  # incomplete: never scored
    ledger = SeriesLedger.open(series / "ledger.jsonl", Decimal("1.00"))
    settled = ledger.settled[f"{lost}/{journal[0]['doc_id']}"]
    assert settled == (Decimal(journal[0]["cost_usd"]), journal[0]["cost_basis"])
    assert len(ledger.unsettled) == 1  # the call in flight stays charged at its estimate
    analysis = analyse(series, dataset)
    assert lost not in {r["run_id"] for r in analysis["runs"]}
    # A completed run leaves no journal behind.
    assert not list((series / "runs").glob("*-r1-*/predictions.partial.jsonl"))


def test_a_truncated_ledger_is_caught_for_an_interrupted_run(setup: Any) -> None:
    config, endpoint, factory, lost = _killed_mid_run(setup)
    series, _ = _paths(config)
    ledger = series / "ledger.jsonl"
    lines = ledger.read_text("utf-8").splitlines()
    # The run's completed call (reserve + settle) is lost; its in-flight reservation remains,
    # so the old "any ledger entry" check passed while spending went missing.
    tail = [json.loads(line) for line in lines[-3:]]
    assert [e["event"] for e in tail] == ["reserve", "settle", "reserve"]
    assert all(e["call_id"].startswith(f"{lost}/") for e in tail)
    ledger.write_text("\n".join([*lines[:-3], lines[-1]]) + "\n", encoding="utf-8")
    _refused_without_a_call(config, endpoint, factory, "in the journal but not in the ledger")


def test_an_interrupted_run_whose_journal_and_ledger_disagree_is_refused(setup: Any) -> None:
    config, endpoint, factory, lost = _killed_mid_run(setup)
    series, _ = _paths(config)
    journal = series / "runs" / lost / "predictions.partial.jsonl"
    rows = _rows(journal)
    _write_rows(journal, [{**rows[0], "cost_usd": "0.5"}])
    _refused_without_a_call(config, endpoint, factory, "disagree on cost")
    journal.unlink()  # the journal itself lost: the ledger's settled call has no record
    _refused_without_a_call(config, endpoint, factory, "missing from the journal")


def test_a_crash_between_journal_and_settlement_is_accepted(setup: Any) -> None:
    """The journal is written before the ledger settles; the reservation still charges it."""
    config, _endpoint, factory, lost = _killed_mid_run(setup)
    series, _ = _paths(config)
    ledger = SeriesLedger.open(series / "ledger.jsonl", Decimal("1.00"))
    (in_flight,) = ledger.unsettled
    journal = series / "runs" / lost / "predictions.partial.jsonl"
    rows = _rows(journal)
    _write_rows(journal, [*rows, {**rows[0], "doc_id": in_flight.split("/", 1)[1]}])
    _with_replacements(config, [lost])
    result = run_phase(config, "repeats", allow_live=True, client_factory=factory)
    assert result.stopped is None and lost in result.skipped  # never retried under its own id
