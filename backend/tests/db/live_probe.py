"""A fresh-process probe of the live CLI path with the real OpenAI SDK on a mocked HTTP
transport (no network, no key, no paid call). Run by test_investigation_live_probe.py as
``python -I live_probe.py <config> <out> <mode>``; prints one JSON line: rc and requests.

Modes: ``clean`` (an honest scripted model), ``peek-labels`` (the HTTP handler reads a
scorer-only file on the 3rd request), ``peek-results`` (it reads an earlier run's results),
``no-warm`` (the offline SDK warm-up is disabled: reproduces GPT's finding 1, diagnostic only),
``bad-accounting`` (reconciliation is forced to fail, as if a charge were unrecorded).
"""

import json
import re
import socket
import sys
from pathlib import Path
from typing import Any

import httpx2
import openai

CONFIG, OUT, MODE = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
ROOT = Path(__file__).resolve().parents[3]
EXPECTED = ROOT / "evaluations/datasets/investigation/dev-investigation-v1/expected/inv-001.json"
RESULTS = ROOT / "evaluations/results/2026-12-18-m5-investigation-mock-dev/results.json"
requests: list[int] = []

_connect = socket.socket.connect


def _loopback_only(self: socket.socket, address: Any) -> Any:
    host = address[0] if isinstance(address, tuple) else str(address)
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"probe: network access to {host} refused")
    return _connect(self, address)


socket.socket.connect = _loopback_only  # type: ignore[method-assign,assignment]


def _reply(output: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": f"resp_{len(requests)}",
            "object": "response",
            "created_at": 1_800_000_000,
            "model": "gpt-6-luna-probe",
            "status": "completed",
            "incomplete_details": None,
            "output": [output],
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "usage": {
                "input_tokens": 900,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens": 60,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 960,
            },
        },
    )


def handler(request: httpx2.Request) -> httpx2.Response:
    requests.append(1)
    if len(requests) == 3 and MODE == "peek-labels":
        EXPECTED.read_bytes()
    if len(requests) == 3 and MODE == "peek-results":
        RESULTS.read_bytes()
    body = json.loads(request.content)
    exc_id = re.search(r"EX-inv-\d+-[a-z]+", json.dumps(body["input"])).group()  # type: ignore[union-attr]
    answered = any(item.get("type") == "function_call_output" for item in body["input"])
    if body.get("tools") and not answered:
        return _reply(
            {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call-1",
                "name": "get_exception",
                "arguments": json.dumps({"exception_id": exc_id}),
                "status": "completed",
            }
        )
    proposal: dict[str, Any] = {
        "exception_id": exc_id,
        "label": "abstain",
        "rationale": "probe",
        "claims": [],
        "confidence": "low",
        "abstained": True,
        "abstain_reason": "missing_evidence",
    }
    return _reply(
        {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": json.dumps(proposal), "annotations": []}],
        }
    )


def fake_client(*args: Any, **kwargs: Any) -> openai.OpenAI:
    return openai.OpenAI(
        api_key="sk-probe-not-a-key",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


import ledgerlens.evaluation.openai_provider as openai_provider  # noqa: E402
import ledgerlens.investigation.providers as providers  # noqa: E402
from ledgerlens.evaluation import investigation_eval  # noqa: E402

openai_provider.make_client = fake_client
if MODE == "no-warm":
    providers.warm_openai_sdk = lambda: None
if MODE == "bad-accounting":
    _reconcile = investigation_eval.reconcile

    def _unreconciled(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {**_reconcile(*args, **kwargs), "reconciled": False}

    investigation_eval.reconcile = _unreconciled
rc = investigation_eval.main(["--config", str(CONFIG), "--out", str(OUT), "--allow-live"])
print(json.dumps({"rc": rc, "requests": len(requests)}))
