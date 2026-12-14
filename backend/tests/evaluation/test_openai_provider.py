"""OpenAI provider: mocked integration tests (no network, no paid calls, no real key).

The real ``openai`` SDK client is used with an ``httpx2.MockTransport``, so request
serialisation and response parsing are exercised exactly as in a live run, but every HTTP
exchange is answered locally. A socket guard fails any test that tries to reach the network.
"""

import base64
import hashlib
import json
import socket
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import openai
import pytest

from ledgerlens.evaluation import harness
from ledgerlens.evaluation.__main__ import main
from ledgerlens.evaluation.budget import Budget, Price, PricingTable
from ledgerlens.evaluation.harness import (
    Dataset,
    LiveCallsNotAllowed,
    load_dataset,
    predict,
    run_experiment,
)
from ledgerlens.evaluation.openai_provider import (
    EXTRACTION_SCHEMA,
    NEUTRAL_FILENAME,
    PROMPT,
    PROMPT_VERSION,
    RAW_EXTRACTION_SCHEMA,
    RAW_PROMPT,
    RAW_PROMPT_VERSION,
    OpenAIProvider,
    OpenAISettings,
    estimate_usage,
    make_client,
    prompt_sha256,
    schema_sha256,
)
from ledgerlens.evaluation.providers import ProviderError
from ledgerlens.extraction.schema import Invoice, InvoiceLine
from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.dataset import write_dataset

SENTINEL_KEY = "sk-test-SENTINEL-never-leaks-0123456789"
MODEL = "gpt-6-luna"

Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def dataset(tmp_path: Path) -> Dataset:
    write_dataset(tmp_path / "ds" / "v0", seed=99, count=3)
    return load_dataset(tmp_path / "ds" / "v0")


def _client(handler: Handler) -> openai.OpenAI:
    return openai.OpenAI(
        api_key=SENTINEL_KEY,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


def _invoice_json(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "invoice_number": "INV-1",
        "invoice_date": "2026-03-12",
        "supplier_name": "Acme Tools",
        "supplier_tax_id": None,
        "po_ref": "PO-1",
        "service_period": None,
        "notes": None,
        "lines": [
            {
                "item_code": "A1",
                "description": "Hex bolt",
                "qty": 10,
                "unit_price": "50.00",
                "tax_rate": "0.18",
                "line_net": "500.00",
                "line_tax": None,
            }
        ],
        "subtotal": "500.00",
        "tax_total": "90.00",
        "total": "590.00",
    }
    return {**data, **overrides}


def _response(
    *,
    text: str | None = None,
    status: str = "completed",
    refusal: str | None = None,
    usage: tuple[int, int] = (5000, 400),
    incomplete: str | None = None,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if refusal is not None:
        content.append({"type": "refusal", "refusal": refusal})
    else:
        body = json.dumps(_invoice_json()) if text is None else text
        content.append({"type": "output_text", "text": body, "annotations": []})
    return {
        "id": "resp_test",
        "object": "response",
        "created_at": 1_800_000_000,
        "model": f"{MODEL}-2026-11-01",
        "status": status,
        "incomplete_details": {"reason": incomplete} if incomplete else None,
        "output": [
            {
                "type": "message",
                "id": "msg_test",
                "role": "assistant",
                "status": "completed",
                "content": content,
            }
        ],
        "parallel_tool_calls": False,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": usage[0],
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": usage[1],
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": usage[0] + usage[1],
        },
    }


class Recorder:
    """A mock OpenAI endpoint that records every request body it receives."""

    def __init__(self, reply: Callable[[httpx2.Request], httpx2.Response] | None = None) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.headers: list[httpx2.Headers] = []
        self._reply = reply or (lambda _: httpx2.Response(200, json=_response()))

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.headers.append(request.headers)
        return self._reply(request)


def _provider(handler: Handler, **kwargs: Any) -> OpenAIProvider:
    return OpenAIProvider(client=_client(handler), model=MODEL, **kwargs)


# --- request ----------------------------------------------------------------------------------


def test_request_carries_only_the_document_prompt_and_strict_schema(dataset: Dataset) -> None:
    recorder = Recorder()
    document = dataset.documents[0]
    data = document.path.read_bytes()

    _provider(recorder).extract(data)

    (body,) = recorder.bodies
    assert body["model"] == MODEL
    assert body["instructions"] == PROMPT
    assert body["store"] is False
    assert body["max_output_tokens"] == 4000
    assert body["reasoning"] == {"effort": "none"}
    assert body["text"]["format"] == {
        "type": "json_schema",
        "name": "invoice_extraction",
        "strict": True,
        "schema": EXTRACTION_SCHEMA,
    }
    (message,) = body["input"]
    (part,) = message["content"]
    assert part["type"] == "input_file"
    assert part["filename"] == NEUTRAL_FILENAME  # never the dataset's file name
    assert part["file_data"] == "data:application/pdf;base64," + base64.b64encode(data).decode()
    # Nothing identifying the dataset reaches the model.
    serialised = json.dumps(body)
    assert document.doc_id not in serialised
    assert document.path.name not in serialised
    # The key travels only as the auth header, never in the body.
    assert SENTINEL_KEY not in serialised
    assert recorder.headers[0]["authorization"] == f"Bearer {SENTINEL_KEY}"


def test_request_hash_covers_the_exact_model_visible_request(dataset: Dataset) -> None:
    data = dataset.documents[0].path.read_bytes()
    recorder = Recorder()
    provider = _provider(recorder)

    first = provider.extract(data).request_sha256
    second = provider.extract(data).request_sha256
    other_prompt = _provider(recorder, max_output_tokens=2000).extract(data).request_sha256

    assert first == second == provider.request_sha256(data)
    assert other_prompt != first  # any change to what is sent changes the hash


# --- response ---------------------------------------------------------------------------------


def test_valid_response_is_parsed_and_validated_as_untrusted_output(dataset: Dataset) -> None:
    data = dataset.documents[0].path.read_bytes()

    response = _provider(Recorder()).extract(data)

    # Nulls for absent optional fields are dropped, so the schema sees them as absent.
    assert "supplier_tax_id" not in response.raw
    assert "line_tax" not in response.raw["lines"][0]
    invoice, result = validate_raw(response.raw)
    assert invoice is not None and result.outcome == "valid"
    assert response.usage.input_tokens == 5000 and response.usage.output_tokens == 400
    assert response.served_model == f"{MODEL}-2026-11-01"


@pytest.mark.parametrize(
    ("reply", "billing"),
    [
        (lambda _: httpx2.Response(400, json={"error": {"message": "bad"}}), "not_billed"),
        (lambda _: httpx2.Response(401, json={"error": {"message": "no key"}}), "not_billed"),
        (lambda _: httpx2.Response(429, json={"error": {"message": "slow down"}}), "not_billed"),
        (lambda _: httpx2.Response(408, json={"error": {"message": "timeout"}}), "unknown"),
        (lambda _: httpx2.Response(500, json={"error": {"message": "oops"}}), "unknown"),
        (lambda _: httpx2.Response(503, json={"error": {"message": "busy"}}), "unknown"),
    ],
)
def test_http_errors_map_to_billing_classes(dataset: Dataset, reply: Handler, billing: str) -> None:
    data = dataset.documents[0].path.read_bytes()

    with pytest.raises(ProviderError) as caught:
        _provider(Recorder(reply)).extract(data)

    assert caught.value.billing == billing
    assert SENTINEL_KEY not in str(caught.value)


@pytest.mark.parametrize("error", [httpx2.ReadTimeout, httpx2.ConnectError])
def test_transport_failures_are_uncertain_billing(dataset: Dataset, error: type[Exception]) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise error("simulated", request=request)  # type: ignore[call-arg]

    with pytest.raises(ProviderError) as caught:
        _provider(fail).extract(dataset.documents[0].path.read_bytes())

    assert caught.value.billing == "unknown"


@pytest.mark.parametrize(
    "body",
    [
        _response(status="incomplete", incomplete="max_output_tokens", text='{"invoice_n'),
        _response(refusal="I can't help with that."),
        _response(text="not json at all"),
    ],
)
def test_unusable_responses_are_billed_failures_with_reported_usage(
    dataset: Dataset, body: dict[str, Any]
) -> None:
    reply: Handler = lambda _: httpx2.Response(200, json=body)  # noqa: E731

    with pytest.raises(ProviderError) as caught:
        _provider(Recorder(reply)).extract(dataset.documents[0].path.read_bytes())

    assert caught.value.billing == "billed"
    assert caught.value.usage is not None and caught.value.usage.input_tokens == 5000


def test_sdk_retries_are_disabled_so_every_attempt_is_accounted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", SENTINEL_KEY)

    client = make_client(OpenAISettings(_env_file=None))

    assert client.max_retries == 0


# --- estimate and budget ----------------------------------------------------------------------


def test_estimate_is_a_conservative_upper_bound(dataset: Dataset) -> None:
    data = dataset.documents[0].path.read_bytes()
    provider = _provider(Recorder())

    estimate = provider.estimate(data)

    fixed_bytes = len(PROMPT.encode()) + len(json.dumps(EXTRACTION_SCHEMA).encode())
    assert estimate.output_tokens == provider.max_output_tokens
    # One page: at least the prompt, schema and the page's image bound, times the margin.
    assert estimate.input_tokens >= (fixed_bytes + provider.image_tokens_per_page_bound) * 5 // 4


def test_harness_charges_openai_usage_by_the_pricing_table(dataset: Dataset) -> None:
    pricing = PricingTable("t", {MODEL: Price(Decimal("0.10"), Decimal("0.50"))})

    run = predict(dataset, _provider(Recorder()), pricing, Budget(Decimal("1")))

    # 5,000 in x $0.10/M + 400 out x $0.50/M = $0.0005 + $0.0002 per document
    assert run.status == "completed"
    assert {p.cost_usd for p in run.predictions} == {Decimal("0.000700")}
    assert {p.cost_basis for p in run.predictions} == {"actual"}


def test_timeouts_are_charged_their_estimate(dataset: Dataset) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("simulated", request=request)

    pricing = PricingTable("t", {MODEL: Price(Decimal("0.10"), Decimal("0.50"))})
    provider = _provider(fail)

    run = predict(dataset, provider, pricing, Budget(Decimal("1")))

    assert {p.cost_basis for p in run.predictions} == {"estimated_upper_bound"}
    assert all(p.cost_usd > 0 for p in run.predictions)


# --- schema -----------------------------------------------------------------------------------


def test_output_schema_mirrors_the_invoice_models() -> None:
    line_schema = EXTRACTION_SCHEMA["properties"]["lines"]["items"]

    assert set(EXTRACTION_SCHEMA["properties"]) == set(Invoice.model_fields)
    assert set(line_schema["properties"]) == set(InvoiceLine.model_fields)
    for schema in (EXTRACTION_SCHEMA, line_schema):  # strict mode: every key required
        assert set(schema["required"]) == set(schema["properties"])
        assert schema["additionalProperties"] is False


def test_output_schema_marks_exactly_the_optional_fields_nullable() -> None:
    def nullable(schema: dict[str, Any]) -> set[str]:
        return {
            name
            for name, prop in schema["properties"].items()
            if isinstance(prop.get("type"), list) and "null" in prop["type"]
        }

    line_schema = EXTRACTION_SCHEMA["properties"]["lines"]["items"]

    assert nullable(EXTRACTION_SCHEMA) == {
        name for name, field in Invoice.model_fields.items() if not field.is_required()
    }
    assert nullable(line_schema) == {
        name for name, field in InvoiceLine.model_fields.items() if not field.is_required()
    }


# --- key handling, live gate and end-to-end run -----------------------------------------------


def test_missing_key_fails_before_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        make_client(OpenAISettings(_env_file=None))


def test_settings_never_reveal_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", SENTINEL_KEY)

    settings = OpenAISettings(_env_file=None)

    assert SENTINEL_KEY not in repr(settings) and SENTINEL_KEY not in str(settings)


def _openai_config(tmp_path: Path) -> Path:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=3)
    (tmp_path / "pricing.toml").write_text(
        f'version = "t"\n[models.{MODEL}]\n'
        'input_usd_per_mtok = "0.10"\noutput_usd_per_mtok = "0.50"\n'
    )
    values = {
        "experiment": "toy-openai",
        "dataset": "datasets/toy/v0",
        "split": "dev",
        "provider": "openai",
        "model": MODEL,
        "prompt_version": "openai-extract-v1",
        "budget_usd": "0.10",
        "pricing": "pricing.toml",
        "output_dir": "runs",
        "reasoning_effort": "none",
    }
    path = tmp_path / "experiment.toml"
    path.write_text(
        "".join(f'{k} = "{v}"\n' for k, v in values.items()) + "max_output_tokens = 4000\n"
    )
    return path


@pytest.fixture
def mocked_openai(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorder]:
    recorder = Recorder()
    monkeypatch.setattr(harness, "make_client", lambda: _client(recorder))
    yield recorder


def test_live_provider_is_refused_without_explicit_permission(
    tmp_path: Path, mocked_openai: Recorder, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _openai_config(tmp_path)

    with pytest.raises(LiveCallsNotAllowed):
        run_experiment(config)
    assert main(["--config", str(config)]) == 5
    assert "--allow-live" in capsys.readouterr().err
    assert mocked_openai.bodies == []  # no request was made
    assert not (tmp_path / "runs").exists()


def test_end_to_end_mocked_openai_run_never_records_the_key(
    tmp_path: Path, mocked_openai: Recorder, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(_openai_config(tmp_path)), "--allow-live"]) == 0

    (run_dir,) = (tmp_path / "runs").iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert manifest["leakage_checks"]["scorer_only_paths_untouched"]["status"] == "passed"
    assert manifest["leakage_checks"]["label_perturbation_invariant"]["status"] == "skipped"
    assert manifest["model"]["served_models"] == [f"{MODEL}-2026-11-01"]
    settings = manifest["provider_settings"]
    assert {k: settings[k] for k in ("max_output_tokens", "reasoning_effort", "detail")} == {
        "max_output_tokens": 4000,
        "reasoning_effort": "none",
        "detail": "high",  # the provider default, recorded as used
    }
    assert settings["prompt_sha256"] == hashlib.sha256(PROMPT.encode()).hexdigest()
    assert len(settings["schema_sha256"]) == 64
    assert manifest["cost_usd"] == "0.002100"  # 3 x $0.0007
    assert manifest["estimated_tokens"]["output"] == 3 * 4000
    assert len(mocked_openai.bodies) == 3
    captured = capsys.readouterr()
    for path in run_dir.iterdir():
        assert SENTINEL_KEY not in path.read_text(encoding="utf-8"), path.name
    assert SENTINEL_KEY not in captured.out + captured.err


def test_openai_options_are_rejected_for_other_providers(tmp_path: Path) -> None:
    path = _openai_config(tmp_path)
    text = path.read_text().replace('provider = "openai"', 'provider = "rules"')
    text = text.replace(f'model = "{MODEL}"', 'model = "rules-baseline"')
    path.write_text(text)

    with pytest.raises(ValueError, match="openai"):
        run_experiment(path)


# --- Pipeline B: raw amounts (M2 step 7) ----------------------------------------------------

# Recorded in the committed prototype run manifests: Pipeline A must stay byte-identical.
PIPELINE_A_PROMPT_SHA256 = "8124375aa6056855923c91d8f6688ea16bd5df7d00b84d3921e233e3b6bc658e"
PIPELINE_A_SCHEMA_SHA256 = "f1d3ab4bd196d87cd3d0a89d373b69564465263b4ff6aefac2ef6e05797014e5"


def test_pipeline_a_prompt_and_schema_are_unchanged() -> None:
    assert prompt_sha256(PROMPT_VERSION) == PIPELINE_A_PROMPT_SHA256
    assert schema_sha256(PROMPT_VERSION) == PIPELINE_A_SCHEMA_SHA256


def test_raw_prompt_differs_only_in_the_money_rule() -> None:
    a, b = PROMPT.splitlines(), RAW_PROMPT.splitlines()
    assert len(a) == len(b)
    changed = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    assert len(changed) == 1
    assert changed[0][0].startswith("- Money:") and changed[0][1].startswith("- Money:")
    assert "as printed" in changed[0][1]


def _paths(schema: Any, prefix: str = "") -> dict[str, Any]:
    """Leaf property schemas by dotted path."""
    result = {}
    for name, sub in schema["properties"].items():
        if sub.get("type") == "object":
            result.update(_paths(sub, f"{prefix}{name}."))
        elif sub.get("type") == "array":
            result.update(_paths(sub["items"], f"{prefix}{name}[]."))
        else:
            result[f"{prefix}{name}"] = sub
    return result


def test_raw_schema_differs_only_in_the_money_fields() -> None:
    a, b = _paths(EXTRACTION_SCHEMA), _paths(RAW_EXTRACTION_SCHEMA)
    assert a.keys() == b.keys()
    differing = {path for path in a if a[path] != b[path]}
    assert differing == {
        "lines[].unit_price",
        "lines[].line_net",
        "lines[].line_tax",
        "subtotal",
        "tax_total",
        "total",
    }
    assert b["subtotal"] == {"type": "string", "minLength": 1, "maxLength": 40}
    assert b["lines[].line_tax"]["type"] == ["string", "null"]
    assert "pattern" not in b["total"]


def test_raw_provider_sends_the_raw_prompt_and_schema(dataset: Dataset) -> None:
    recorder = Recorder()
    provider = _provider(recorder, prompt_version=RAW_PROMPT_VERSION)
    document = dataset.documents[0].path.read_bytes()
    provider.extract(document)
    body = recorder.bodies[0]
    assert body["instructions"] == RAW_PROMPT
    assert body["text"]["format"]["schema"] == RAW_EXTRACTION_SCHEMA
    assert provider.amount_mode == "raw"
    # Pipeline A's request for the same document is unchanged by the new option.
    a = _provider(recorder)
    assert a.request_body(document)["instructions"] == PROMPT
    assert a.amount_mode == "normalised"
    assert provider.request_sha256(document) != a.request_sha256(document)


def test_unknown_prompt_version_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown prompt version"):
        _provider(Recorder(), prompt_version="openai-extract-v9")


def test_estimate_needs_no_client_and_matches_the_provider(dataset: Dataset) -> None:
    document = dataset.documents[0].path.read_bytes()
    for version in (PROMPT_VERSION, RAW_PROMPT_VERSION):
        provider = _provider(Recorder(), prompt_version=version)
        assert provider.estimate(document) == estimate_usage(
            document, version, max_output_tokens=4000, image_tokens_per_page=4000
        )
